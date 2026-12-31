"""Manual sales. Order snapshots and finished-stock changes commit together."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, ForeignKey, String, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm.exc import StaleDataError

from backend.app.core.auth import RequireAdminIfAuthEnabled
from backend.app.core.database import Base, get_db
from backend.app.models.business_product import BusinessProduct, StockMovement
from backend.app.schemas.not_null import IgnoresNullForRequiredColumns

sales_admin = RequireAdminIfAuthEnabled()
router = APIRouter(prefix="/sales", dependencies=[sales_admin])
DB = Annotated[AsyncSession, Depends(get_db, scope="function")]
Money = Annotated[int, Field(strict=True, ge=0, le=2147483647)]
Key = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
PathKey = Annotated[int, Field(gt=0, le=2147483647)]


class Customer(Base):
    __tablename__ = "custom_business_customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    contact: Mapped[str] = mapped_column(String(255))
    address: Mapped[str] = mapped_column(String(600))
    notes: Mapped[str] = mapped_column(String(1000))
    revision: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {"version_id_col": revision}


class Sale(Base):
    __tablename__ = "custom_business_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("custom_business_customers.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    status: Mapped[str] = mapped_column(String(20), default="open")
    snapshot: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {"version_id_col": revision}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CustomerIn(Input):
    name: str = Field(min_length=1, max_length=150)
    contact: str = Field(default="", max_length=255)
    address: str = Field(default="", max_length=600)
    notes: str = Field(default="", max_length=1000)


class EditCustomer(IgnoresNullForRequiredColumns):
    __orm_table__ = "custom_business_customers"
    revision: Key
    name: str | None = Field(default=None, min_length=1, max_length=150)
    contact: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=600)
    notes: str | None = Field(default=None, max_length=1000)


class Line(Input):
    product_id: Key
    quantity: int = Field(strict=True, ge=1, le=10000)
    price: Money
    cost: Money


class OrderIn(Input):
    customer_id: Key
    channel: Literal["Direct", "Etsy", "eBay", "Other"]
    reference: str = Field(default="", max_length=100)
    items: list[Line] = Field(min_length=1, max_length=50)
    shipping: Money
    freight: Money
    fees: Money
    packaging: Money


class Change(Input):
    revision: Key
    action: Literal["allocate", "cancel", "ship", "complete"]


async def save(db: AsyncSession, row):
    try:
        await db.commit()
    except (IntegrityError, StaleDataError) as exc:
        await db.rollback()
        raise HTTPException(409, "Record or stock changed. Reload before retrying.") from exc
    await db.refresh(row)
    return row


async def current(db: AsyncSession, model, key: PathKey, revision: int | None = None):
    row = await db.get(model, key)
    if row is None:
        raise HTTPException(404, "Record not found")
    if revision is not None and row.revision != revision:
        raise HTTPException(409, "Record changed. Reload before retrying.")
    return row


@router.get("/customers")
async def customers(db: DB):
    return (await db.scalars(select(Customer).order_by(Customer.name, Customer.id))).all()


@router.post("/customers", status_code=201)
async def add_customer(data: CustomerIn, db: DB):
    row = Customer(**data.model_dump())
    db.add(row)
    return await save(db, row)


@router.put("/customers/{key}")
async def edit_customer(key: PathKey, data: EditCustomer, db: DB):
    row = await current(db, Customer, key, data.revision)
    for field, value in data.model_dump(exclude={"revision"}, exclude_unset=True).items():
        setattr(row, field, value)
    return await save(db, row)


def summary(row: Sale):
    data = row.snapshot
    revenue = data["shipping"] + sum(i["price"] * i["quantity"] for i in data["items"])
    costs = data["fees"] + data["packaging"] + sum(i["cost"] * i["quantity"] for i in data["items"])
    return {
        **data, "id": row.id, "revision": row.revision, "status": row.status, "created_at": row.created_at,
        "revenue": revenue, "profit": revenue - costs - data["freight"],
        "adjusted_profit": revenue - costs - (data.get("shipment") or {}).get("actual", data["freight"]),
    }


@router.get("/orders")
async def orders(db: DB):
    return [summary(row) for row in await db.scalars(select(Sale).order_by(Sale.id.desc()))]


@router.post("/orders", status_code=201)
async def create_order(data: OrderIn, db: DB):
    customer = await current(db, Customer, data.customer_id)
    ids = {line.product_id for line in data.items}
    if len(ids) != len(data.items):
        raise HTTPException(422, "Combine duplicate products into a single line")
    products = {p.id: p for p in await db.scalars(select(BusinessProduct).where(BusinessProduct.id.in_(ids)))}
    snapshot = data.model_dump()
    snapshot.update(customer=customer.name, address=customer.address)
    for line in snapshot["items"]:
        product = products.get(line["product_id"])
        if not product or not product.active:
            raise HTTPException(409, "Select active products only")
        line.update(name=product.name, sku=product.sku, allocated=0)
    row = Sale(customer_id=customer.id, snapshot=snapshot, status='open')
    db.add(row)
    return summary(await save(db, row))


@router.post("/orders/{key}")
async def change_order(key: PathKey, data: Change, db: DB, actor=sales_admin):
    row = await current(db, Sale, key, data.revision)
    allowed = {"open": {"allocate", "cancel"}, "production": {"allocate", "cancel"},
               "ready": {"ship", "cancel"}, "shipped": {"complete"}}
    if row.snapshot.get("pending") or (data.action == "cancel" and row.snapshot.get("shipment")):
        raise HTTPException(409, "Resolve shipping before changing this order")
    if data.action not in allowed.get(row.status, set()):
        raise HTTPException(409, "Invalid order transition")
    if data.action in {"ship", "complete"}:
        row.status = "shipped" if data.action == "ship" else "completed"
    else:
        items = [dict(item) for item in row.snapshot["items"]]
        cancel = data.action == "cancel"
        movements = []
        for item in sorted(items, key=lambda i: i["product_id"]):
            pid = item["product_id"]
            latest = await db.scalar(select(StockMovement).where(StockMovement.product_id == pid)
                                     .order_by(StockMovement.revision.desc()).limit(1))
            balance = latest.balance if latest else 0
            delta = item["allocated"] if cancel else -min(balance, item["quantity"] - item["allocated"])
            if balance + delta > 2147483647:
                raise HTTPException(409, "Insufficient stock ledger capacity for return")
            if delta:
                item["allocated"] -= delta
                movements.append(StockMovement(
                    product_id=pid, revision=(latest.revision if latest else 0) + 1, delta=delta,
                    balance=balance + delta, reason=f"Order #{key} · {data.action}",
                    actor_id=getattr(actor, "id", None),
                ))
        db.add_all(movements)
        row.snapshot = {**row.snapshot, "items": items}
        ready = all(i["allocated"] == i["quantity"] for i in items)
        row.status = "cancelled" if cancel else ("ready" if ready else "production")
    return summary(await save(db, row))
