"""Business analytics over immutable manual-order snapshots.

All values are integer USD cents. Analytics is read-only, excludes cancelled
orders by default, and reports missing cost inputs instead of silently treating
them as zero. No customer address or contact data is exported.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.routes.business_orders import Sale
from backend.app.core.auth import RequireAdminIfAuthEnabled
from backend.app.core.database import get_db

_admin = RequireAdminIfAuthEnabled()
router = APIRouter(prefix="/analytics", tags=["custom-business"], dependencies=[_admin])
DB = Annotated[AsyncSession, Depends(get_db, scope="function")]


def _cents(value) -> int | None:
    if value is None:
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def _line_totals(items) -> tuple[int, int, list[str]]:
    revenue = costs = 0
    missing: list[str] = []
    for index, item in enumerate(items if isinstance(items, list) else []):
        quantity = int(item.get("quantity") or 0)
        price = _cents(item.get("price"))
        cost = _cents(item.get("cost"))
        if quantity <= 0:
            missing.append(f"line_{index}_quantity")
            continue
        if price is None:
            missing.append(f"line_{index}_price")
        else:
            revenue += price * quantity
        if cost is None:
            missing.append(f"line_{index}_cost")
        else:
            costs += cost * quantity
    return revenue, costs, missing


def _summary(row: Sale) -> dict:
    snap = row.snapshot or {}
    item_revenue, item_cost, missing = _line_totals(snap.get("items"))
    shipping = _cents(snap.get("shipping"))
    freight_estimate = _cents(snap.get("freight"))
    fees = _cents(snap.get("fees"))
    packaging = _cents(snap.get("packaging"))
    discount = _cents(snap.get("discount")) or 0
    refund = _cents(snap.get("refund")) or 0
    if shipping is None:
        missing.append("shipping")
        shipping = 0
    if fees is None:
        missing.append("fees")
        fees = 0
    if packaging is None:
        missing.append("packaging")
        packaging = 0
    actual = _cents((snap.get("shipment") or {}).get("actual"))
    freight = actual if actual is not None else (freight_estimate or 0)
    if freight_estimate is None and actual is None:
        missing.append("freight")
    revenue = item_revenue + shipping - discount - refund
    costs = item_cost + fees + packaging + freight
    return {
        "id": row.id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "status": row.status,
        "channel": snap.get("channel") or "Unknown",
        "revenue_cents": revenue,
        "costs_cents": costs,
        "profit_cents": revenue - costs,
        "item_revenue_cents": item_revenue,
        "shipping_charged_cents": shipping,
        "freight_cents": freight,
        "freight_basis": "actual" if actual is not None else "estimated",
        "discount_cents": discount,
        "refund_cents": refund,
        "missing_inputs": missing,
    }


async def _rows(db: AsyncSession, start: date | None, end: date | None, channel: str | None, sku: str | None, include_cancelled: bool):
    rows = await db.scalars(select(Sale).order_by(Sale.created_at, Sale.id))
    result = []
    for row in rows:
        if not include_cancelled and row.status == "cancelled":
            continue
        created = row.created_at.date() if row.created_at else None
        if start and (created is None or created < start):
            continue
        if end and (created is None or created > end):
            continue
        summary = _summary(row)
        if channel and summary["channel"].casefold() != channel.casefold():
            continue
        if sku and not any(str(item.get("sku", "")).casefold() == sku.casefold() for item in (row.snapshot or {}).get("items", [])):
            continue
        result.append(summary)
    return result


@router.get("/summary")
async def summary(
    db: DB,
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    channel: str | None = Query(default=None, max_length=50),
    sku: str | None = Query(default=None, max_length=100),
    include_cancelled: bool = False,
):
    rows = await _rows(db, start, end, channel, sku, include_cancelled)
    return {
        "filters": {"start": start, "end": end, "channel": channel, "sku": sku, "include_cancelled": include_cancelled},
        "orders": len(rows),
        "revenue_cents": sum(x["revenue_cents"] for x in rows),
        "costs_cents": sum(x["costs_cents"] for x in rows),
        "profit_cents": sum(x["profit_cents"] for x in rows),
        "estimated_freight_cents": sum(x["freight_cents"] for x in rows if x["freight_basis"] == "estimated"),
        "realized_freight_cents": sum(x["freight_cents"] for x in rows if x["freight_basis"] == "actual"),
        "missing_input_orders": sum(bool(x["missing_inputs"]) for x in rows),
        "by_channel": {
            channel_name: {
                "orders": sum(x["channel"] == channel_name for x in rows),
                "revenue_cents": sum(x["revenue_cents"] for x in rows if x["channel"] == channel_name),
                "costs_cents": sum(x["costs_cents"] for x in rows if x["channel"] == channel_name),
                "profit_cents": sum(x["profit_cents"] for x in rows if x["channel"] == channel_name),
            }
            for channel_name in sorted({x["channel"] for x in rows})
        },
        "rows": rows,
    }


@router.get("/export.csv")
async def export_csv(
    db: DB,
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    channel: str | None = Query(default=None, max_length=50),
    sku: str | None = Query(default=None, max_length=100),
    include_cancelled: bool = False,
):
    rows = await _rows(db, start, end, channel, sku, include_cancelled)
    output = io.StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=["id", "created_at", "status", "channel", "revenue_cents", "costs_cents", "profit_cents",
                    "shipping_charged_cents", "freight_cents", "freight_basis", "discount_cents", "refund_cents", "missing_inputs"],
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({**row, "missing_inputs": ";".join(row["missing_inputs"])})
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=bambuddy-business-analytics.csv"})
