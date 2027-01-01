"""US filament comparisons. No checkout, printer controls or order writes."""

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from uuid import UUID

from backend.app.core.permissions import Permission
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import database
from backend.app.core.auth import RequirePermissionIfAuthEnabled
from backend.app.core.database import get_db
from backend.app.models.filament_deal import Deal, Receipt, Refresh
from backend.app.models.settings import Settings
from backend.app.models.spool import Spool
from backend.app.schemas.not_null import IgnoresNullForRequiredColumns
from backend.app.services import filament_deals as feed
from backend.app.services.filament_deals import Offer, now, rounded
from backend.app.services.filament_sources import discover, searchable

log = logging.getLogger(__name__)
refresh_lock = asyncio.Lock()
next_search = 0.0


def record(deal, offer, stamp):
    if deal.verified_pack:
        if offer.count and offer.grams and any(getattr(offer, k) != v for k, v in deal.verified_pack.items()):
            raise ValueError("Pack changed since verification")
        offer = Offer(**(offer.model_dump() | deal.verified_pack))
    if deal.offer:
        old = Offer(**deal.offer)
        if any(
            getattr(old, k) != getattr(offer, k)
            for k in ("brand", "material", "color", "refill", "grams", "count", "store")
        ):
            raise ValueError("Use a new ID for a different product or pack size")
    deal.offer = offer.model_dump()
    deal.checked = stamp
    deal.missing = False
    rate = offer.rates()["per_kg"]
    if offer.available and rate is not None:
        day = stamp.date().isoformat()
        deal.low = min(deal.low, rate) if deal.low is not None else rate
        previous = [item for item in (deal.history or []) if item[0] != day]
        deal.history = previous[-89:] + [[day, rate]]


def stale(row, stamp):
    return row.missing or row.checked < stamp - timedelta(hours=48)


def present(row, stamp):
    offer = Offer(**row.offer)
    averages = {}
    for days in (30, 60, 90):
        first = (stamp.date() - timedelta(days=days - 1)).isoformat()
        values = [v for day, v in row.history if day >= first]
        averages[days] = rounded(sum(values), len(values)) if values else None
    return {
        **row.offer,
        **offer.rates(),
        "id": row.id,
        "manual": row.source_id is None,
        "checked": row.checked.isoformat() + "Z",
        "stale": stale(row, stamp),
        "history": row.history,
        "averages": averages,
        "low": row.low,
        "favorite": row.favorite,
        "target": row.target,
        "stock_limit": row.stock_limit,
        "alerted": row.alerted and not stale(row, stamp),
    }


async def internal(db):
    value = await db.scalar(select(Settings.value).where(Settings.key == "spoolman_enabled"))
    return (value or "false").lower() != "true"


async def alerts(db):
    from backend.app.services.notification_service import notification_service

    watched = (await db.scalars(select(Deal).where(Deal.target.is_not(None)))).all()
    stock = {}
    if any(row.stock_limit is not None for row in watched) and await internal(db):
        for spool in await db.scalars(select(Spool).where(Spool.archived_at.is_(None))):
            key = tuple((s or "").casefold() for s in (spool.brand, spool.material, spool.color_name))
            stock[key] = stock.get(key, 0) + max(0, spool.label_weight - spool.weight_used)
    elif any(row.stock_limit is not None for row in watched):
        stock = None

    for row in watched:
        offer = Offer(**row.offer)
        price = offer.rates()["per_kg"]
        if stale(row, now()) or price is None:
            continue
        key = tuple(s.casefold() for s in (offer.brand, offer.material, offer.color))
        match = (
            offer.available
            and (offer.price + (offer.shipping or 0)) * 1000 <= row.target * offer.count * offer.grams
            and (row.stock_limit is None or (stock is not None and stock.get(key, 0) <= row.stock_limit))
        )
        total = offer.price + (offer.shipping or 0)
        repeat = (
            match
            and row.alerted
            and row.triggered is not None
            and row.trigger_total is not None
            and row.checked >= row.triggered + timedelta(hours=72)
            and total < row.trigger_total
        )
        if match == row.alerted and not repeat:
            continue
        # Claim the transition before external delivery, even across workers.
        result = await db.execute(
            update(Deal)
            .where(
                Deal.id == row.id,
                Deal.alerted == row.alerted,
                Deal.triggered == row.triggered,
                Deal.target == row.target,
                Deal.checked == row.checked,
                Deal.stock_limit == row.stock_limit,
            )
            .values(alerted=match, triggered=now() if match else None, trigger_total=total if match else None)
        )
        await db.commit()
        if match and result.rowcount:
            shipping = "shipping unknown" if offer.shipping is None else "shipping included"
            await notification_service.on_app_message(
                db,
                sender="Filament Deals",
                title="Filament price target reached",
                message=f"{offer.brand} {offer.material} {offer.color} at {offer.store}: "
                f"${price / 100:.2f}/kg ({shipping}). Check Business → Filament Deals.",
            )
            await db.commit()


async def check_alerts(db):
    try:
        await alerts(db)
    except Exception:
        await db.rollback()
        log.warning("Filament notification check failed")


async def refresh(db, force=False):
    async with refresh_lock:
        config = await db.get(Refresh, 1)
        stamp = now()
        if config and config.attempted:
            wait = timedelta(hours=config.hours)
            if config.failed:
                wait *= 2 ** min(3, config.failures)
            if stamp - config.attempted < wait or (config.retry_after and stamp < config.retry_after):
                if force:
                    raise HTTPException(429, "Refresh is cooling down. Try again later.")
                return
        await db.commit()
        retry_after = None
        try:
            async with asyncio.timeout(30):
                offers = await feed.download()
            existing = {d.source_id: d for d in await db.scalars(select(Deal).where(Deal.source_id.is_not(None)))}
            for key, offer in offers.items():
                deal = existing.pop(key, None) or Deal(source_id=key)
                record(deal, offer, stamp)
                db.add(deal)
            for deal in existing.values():
                deal.missing = True
            await db.flush()
            failed = False
        except Exception as exc:
            retry_after = exc.until if isinstance(exc, feed.Unavailable) else None
            await db.rollback()
            log.warning("Filament feed refresh failed; retaining previous prices")
            failed = True
        config = await db.get(Refresh, 1) or Refresh(id=1)
        config.attempted = stamp
        config.failed = failed
        config.failures = (config.failures or 0) + 1 if failed else 0
        config.retry_after = retry_after
        db.add(config)
        await db.commit()
        if failed and force:
            raise HTTPException(502, "Feed unavailable or invalid. Previous prices retained.")


async def monitor():
    while True:
        await asyncio.sleep(300)
        try:
            async with database.async_session() as db:
                if feed.configured():
                    await refresh(db)
                await check_alerts(db)
        except Exception:
            log.warning("Filament monitor could not complete this check")


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(monitor())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


# Included under the business router's administrator dependency.
router = APIRouter(prefix="/deals", lifespan=lifespan)
session = Depends(get_db, scope="function")


async def lookup(db, deal_id):
    row = await db.get(Deal, deal_id)
    if row is None:
        raise HTTPException(404, "Unknown listing")
    return row


@router.get("")
async def listings(db: AsyncSession = session):
    config = await db.get(Refresh, 1)
    stamp = now()
    currency = await db.scalar(select(Settings.value).where(Settings.key == "currency"))
    return {
        "configured": feed.configured(),
        "searchable": searchable(),
        "provider": feed.provider(),
        "attempted": config.attempted.isoformat() + "Z" if config and config.attempted else None,
        "hours": config.hours if config else 12,
        "failed": bool(config and config.failed),
        "internal": await internal(db),
        "usd": currency in (None, "USD"),
        "items": [present(row, stamp) for row in await db.scalars(select(Deal).order_by(Deal.id))],
    }


class StoreSearch(BaseModel):
    term: str = Field(min_length=2, max_length=80, pattern=r"^[\p{L}\p{N}][\p{L}\p{N} .+/-]*$")


@router.post("/search")
async def search_store(data: StoreSearch):
    global next_search
    if not searchable():
        raise HTTPException(409, "No authorized searchable store configured")
    async with refresh_lock:
        if time.monotonic() < next_search:
            raise HTTPException(429, "Store search is cooling down. Try again later.")
        next_search = time.monotonic() + 30
        try:
            async with asyncio.timeout(25):
                rows = await discover(os.environ["BAMBUDDY_FILAMENT_FEED"], term=data.term)
        except feed.Unavailable as exc:
            if exc.until:
                next_search = max(next_search, time.monotonic() + (exc.until - now()).total_seconds())
            raise HTTPException(502, "Store unavailable. Try again later.") from None
        except Exception:
            raise HTTPException(502, "Store search failed. Check source access and product data.") from None
        return [{**offer.model_dump(), **offer.rates()} for offer in rows.values()]


@router.post("")
async def create(data: Offer, db: AsyncSession = session):
    row = Deal()
    record(row, data, now())
    db.add(row)
    await db.commit()
    return {"id": row.id}


class Schedule(IgnoresNullForRequiredColumns):
    __orm_table__ = "custom_filament_refresh"
    hours: int = Field(ge=1, le=168, strict=True)


@router.put("/schedule")
async def schedule(data: Schedule, db: AsyncSession = session):
    config = await db.get(Refresh, 1) or Refresh(id=1)
    config.hours = data.hours
    db.add(config)
    await db.commit()
    return {"hours": data.hours}


@router.post("/refresh")
async def fetch_prices(db: AsyncSession = session):
    if not feed.configured():
        raise HTTPException(409, "No authorized price feed configured")
    await refresh(db, force=True)
    await check_alerts(db)
    return {"ok": True}


class Price(IgnoresNullForRequiredColumns):
    __orm_table__ = "custom_filament_deals"
    price: int = Field(ge=1, le=10000000, strict=True)
    shipping: int | None = Field(ge=0, le=10000000, strict=True)
    available: bool = Field(strict=True)


@router.put("/{deal_id}/price")
async def quote(deal_id: int, data: Price, db: AsyncSession = session):
    row = await lookup(db, deal_id)
    if row.source_id is not None:
        raise HTTPException(409, "Only manual prices can be edited")
    record(row, Offer(**(row.offer | data.model_dump())), now())
    await db.commit()
    await check_alerts(db)
    return {"ok": True}


class PackVerification(BaseModel):
    count: int = Field(ge=1, le=1000, strict=True)
    grams: int = Field(ge=1, le=50000, strict=True)
    checked: str


@router.post("/{deal_id}/verify")
async def verify_pack(deal_id: int, data: PackVerification, db: AsyncSession = session):
    row = await lookup(db, deal_id)
    offer = Offer(**row.offer)
    if (offer.count and offer.grams) or row.checked.isoformat() + "Z" != data.checked or stale(row, now()):
        raise HTTPException(409, "Listing changed or stale. Refresh and review again.")
    fields = {"count": data.count, "grams": data.grams}
    if any(getattr(offer, k) not in (None, v) for k, v in fields.items()):
        raise HTTPException(422, "Cannot change an existing pack measurement")
    result = await db.execute(
        update(Deal)
        .where(Deal.id == row.id, Deal.checked == row.checked, Deal.verified_pack.is_(None))
        .values(verified_pack=fields)
    )
    if result.rowcount != 1:
        raise HTTPException(409, "Already reviewed")
    row.offer = offer.model_dump() | fields
    record(row, Offer(**row.offer), row.checked)
    await db.commit()
    return {"ok": True}


class Watch(IgnoresNullForRequiredColumns):
    __orm_table__ = "custom_filament_deals"
    favorite: bool = Field(strict=True)
    target: int | None = Field(ge=1, le=10000000, strict=True)
    stock_limit: int | None = Field(ge=0, le=1000000, strict=True)


@router.put("/{deal_id}/watch")
async def watch(deal_id: int, data: Watch, db: AsyncSession = session):
    row = await lookup(db, deal_id)
    if data.target is not None and Offer(**row.offer).rates()["per_kg"] is None:
        raise HTTPException(422, "Pack size and net weight required for alerts")
    if data.stock_limit is not None and (data.target is None or not await internal(db)):
        raise HTTPException(422, "A target and internal inventory are required")
    row.favorite = data.favorite
    row.target = data.target
    row.stock_limit = data.stock_limit
    if data.target is None:
        row.alerted = False
    await db.commit()
    await check_alerts(db)
    return {"ok": True}


class Receive(BaseModel):
    key: UUID
    confirmed: bool = Field(strict=True)
    quantity: int = Field(ge=1, le=100, strict=True)
    total_cents: int = Field(ge=1, le=10000000, strict=True)


@router.post("/{deal_id}/receive", dependencies=[RequirePermissionIfAuthEnabled(Permission.INVENTORY_UPDATE)])
async def receive(deal_id: int, data: Receive, db: AsyncSession = session):
    from backend.app.api.routes.inventory import bulk_create_spools
    from backend.app.schemas.spool import SpoolBulkCreate, SpoolCreate

    if not data.confirmed:
        raise HTTPException(422, "Confirm receipt first")
    row = await lookup(db, deal_id)
    item = Offer(**row.offer)
    currency = await db.scalar(select(Settings.value).where(Settings.key == "currency"))
    if not item.grams or not item.count or not await internal(db) or currency not in (None, "USD"):
        raise HTTPException(409, "Verified pack and USD internal inventory required")
    db.add(Receipt(key=str(data.key), deal_id=deal_id, quantity=data.quantity, total_cents=data.total_cents))
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Receipt already recorded. Check inventory.") from exc
    # The standard bulk endpoint commits both the receipt and the inherited spool metadata.
    spool = SpoolCreate(
        material=item.material,
        brand=item.brand,
        color_name=item.color,
        label_weight=item.grams,
        cost_per_kg=data.total_cents * 10 / (data.quantity * item.grams),
        note=f"Filament Deals receipt {data.key} · {data.quantity} units · USD {data.total_cents / 100:.2f}",
    )
    await bulk_create_spools(SpoolBulkCreate(spool=spool, quantity=data.quantity), db, None)
    return {"quantity": data.quantity}
