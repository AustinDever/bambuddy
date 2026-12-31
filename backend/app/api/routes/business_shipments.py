"""One shipment per order, with explicit production purchase and read-only recovery."""

import base64
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field
from sqlalchemy import ForeignKey, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.api.routes.business_orders import DB, Input, Key, Money, PathKey, Sale, current, save, summary
from backend.app.core.auth import RequireAdminIfAuthEnabled
from backend.app.core.database import Base
from backend.app.schemas.not_null import IgnoresNullForRequiredColumns
from backend.app.services import business_labels as labels
from backend.app.services.business_shipping import Parcel

router = APIRouter(prefix="/sales/orders/{key}")
admin = RequireAdminIfAuthEnabled()


class LabelFile(Base):
    __tablename__ = "custom_business_labels"

    order_id: Mapped[int] = mapped_column(ForeignKey("custom_business_orders.id"), primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary)


class Version(Input):
    revision: Key


class Manual(Version, IgnoresNullForRequiredColumns):
    __orm_table__ = "custom_business_orders"
    source: Literal["Etsy", "eBay", "Pirate Ship", "Other"]
    carrier: str = Field(min_length=1, max_length=80)
    service: str = Field(default="", max_length=100)
    tracking: str = Field(min_length=1, max_length=100)
    status: Literal["Label created", "In transit", "Delivered", "Exception", "Returned"]
    actual: Money
    pdf: str | None = Field(default=None, max_length=2796204)


class Prepare(Version):
    destination: labels.Destination
    parcel: Parcel


class Buy(Version):
    rate_id: str = Field(max_length=100)
    confirmed_cents: Money
    confirmation: Literal["BUY POSTAGE"]


def external(user):
    if user is None:
        raise HTTPException(403, "Sign in as administrator to use EasyPost")


def available(row):
    if row.status != "ready" or row.snapshot.get("pending") or row.snapshot.get("shipment"):
        raise HTTPException(409, "Requires a ready order without a label or pending purchase")


async def attach(db, row, shipment):
    row.snapshot = {**row.snapshot, "shipment": shipment, "pending": None, "offer": None}
    return summary(await save(db, row))


@router.put("/shipment")
async def manual_shipment(key: PathKey, data: Manual, db: DB):
    row = await current(db, Sale, key, data.revision)
    existing = row.snapshot.get("shipment") or {}
    if (row.status not in {"ready", "shipped", "completed"} or row.snapshot.get("pending")
            or existing.get("source") == "EasyPost"):
        raise HTTPException(409, "Cannot replace this shipment")
    shipment = data.model_dump(exclude={"revision", "pdf"})
    shipment["has_pdf"] = existing.get("has_pdf", False)
    if existing and existing.get("tracking") != data.tracking and shipment["has_pdf"] and data.pdf is None:
        raise HTTPException(409, "Attach the replacement label when changing tracking")
    if data.pdf is not None:
        try:
            content = base64.b64decode(data.pdf, validate=True)
        except ValueError as exc:
            raise HTTPException(422, "Invalid attachment") from exc
        if len(content) > 2 * 1024 * 1024 or not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
            raise HTTPException(422, "Choose a PDF up to 2 MiB")
        await db.merge(LabelFile(order_id=key, content=content))
        shipment["has_pdf"] = True
    return await attach(db, row, shipment)


@router.get("/label")
async def download_label(key: PathKey, db: DB):
    label = await current(db, LabelFile, key)
    return Response(label.content, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="order-{key}.pdf"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.post("/rates")
async def shipment_rates(key: PathKey, data: Prepare, db: DB, user=admin):
    external(user)
    row = await current(db, Sale, key, data.revision)
    available(row)
    if not labels.configured():
        raise HTTPException(503, "Configure the EasyPost key, sender name and return address")
    try:
        offer = await labels.prepare(data.destination, data.parcel)
    except labels.Unavailable as exc:
        raise HTTPException(502, "No shipment rates available. Check addresses and parcel.") from exc
    offer.update(expires=int(time.time()) + 900, enabled=labels.purchases_enabled())
    row.snapshot = {**row.snapshot, "offer": offer}
    return summary(await save(db, row))


@router.post("/buy")
async def buy_label(key: PathKey, data: Buy, db: DB, user=admin):
    external(user)
    row = await current(db, Sale, key, data.revision)
    available(row)
    offer = row.snapshot.get("offer") or {}
    rate = next((r for r in offer.get("rates", []) if r["id"] == data.rate_id), None)
    if (not labels.purchases_enabled() or not offer.get("enabled") or offer.get("mode") != "production"
            or not rate or rate["mode"] != "production" or rate["cents"] != data.confirmed_cents
            or offer["expires"] <= time.time()):
        raise HTTPException(409, "Request fresh production rates and confirm the exact price")
    pending = {"sid": offer["sid"], "rate": rate}
    # Commit the versioned claim BEFORE the paid call. A timeout must never enable another buy.
    row.snapshot = {**row.snapshot, "pending": pending, "offer": None,
                    "destination": offer["destination"], "parcel": offer["parcel"]}
    await save(db, row)
    try:
        shipment = await labels.buy(pending)
    except labels.Unavailable as exc:
        raise HTTPException(502, "Purchase unconfirmed. Reload and check EasyPost. Do not repurchase.") from exc
    return await attach(db, row, shipment)


@router.post("/refresh")
async def refresh_label(key: PathKey, data: Version, db: DB, user=admin):
    external(user)
    row = await current(db, Sale, key, data.revision)
    record = row.snapshot.get("pending") or row.snapshot.get("shipment")
    if not record or not record.get("sid"):
        raise HTTPException(409, "No EasyPost shipment")
    try:
        shipment = await labels.refresh(record)
    except labels.Unavailable as exc:
        raise HTTPException(502, "Cannot confirm label. Check this shipment ID in EasyPost before taking action.") from exc
    return await attach(db, row, shipment)
