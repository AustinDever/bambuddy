"""Authenticated opaque QR workflows for business products, orders and stock labels.

QR contents are random internal tokens. They never embed names, addresses, order
details, credentials or other business data.
"""

from datetime import UTC, datetime
import secrets

import qrcode
from qrcode.image.svg import SvgImage
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.api.routes.business_orders import Sale
from backend.app.core.auth import RequireAdminIfAuthEnabled
from backend.app.core.database import Base, get_db
from backend.app.models.business_product import BusinessProduct, StockMovement

_admin = RequireAdminIfAuthEnabled()
router = APIRouter(prefix="/business/qr", tags=["custom-business"], dependencies=[_admin])


class BusinessQrCode(Base):
    __tablename__ = "custom_business_qr_codes"
    __table_args__ = (
        UniqueConstraint("target_type", "target_id", name="uq_business_qr_target"),
        CheckConstraint("target_type IN ('product', 'order', 'stock')", name="ck_business_qr_target_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(ForeignKey("custom_business_products.id"), index=True)
    token: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))


class QrResponse(BaseModel):
    kind: str
    target_id: int
    token: str
    value: str
    svg: str
    label: str


class ScanResponse(BaseModel):
    kind: str
    target_id: int
    label: str
    sku: str | None = None
    status: str | None = None
    balance: int | None = None


class ResolveInput(BaseModel):
    token: str = Field(min_length=20, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


async def _target(db: AsyncSession, kind: str, target_id: int):
    if kind in {"product", "stock"}:
        row = await db.get(BusinessProduct, target_id)
        if row is None:
            raise HTTPException(404, "QR target not found")
        return row
    if kind == "order":
        row = await db.get(Sale, target_id)
        if row is None:
            raise HTTPException(404, "QR target not found")
        return row
    raise HTTPException(422, "Unknown QR target type")


def _svg(value: str) -> str:
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=4)
    code.add_data(value)
    code.make(fit=True)
    image = code.make_image(image_factory=SvgImage)
    result = image.to_string()
    return result.decode() if isinstance(result, bytes) else str(result)


async def _scan(db: AsyncSession, row: BusinessQrCode) -> ScanResponse:
    target = await _target(db, row.target_type, row.target_id)
    if row.target_type == "product":
        return ScanResponse(kind=row.target_type, target_id=row.target_id, label=target.name, sku=target.sku)
    if row.target_type == "stock":
        movement = await db.scalar(
            select(StockMovement).where(StockMovement.product_id == row.target_id).order_by(StockMovement.revision.desc())
        )
        return ScanResponse(
            kind=row.target_type, target_id=row.target_id, label=f"{target.name} inventory",
            sku=target.sku, balance=movement.balance if movement else 0,
        )
    return ScanResponse(kind=row.target_type, target_id=row.target_id, label=f"Order #{row.target_id}", status=target.status)


async def _make(db: AsyncSession, kind: str, target_id: int) -> QrResponse:
    await _target(db, kind, target_id)
    row = await db.scalar(select(BusinessQrCode).where(
        BusinessQrCode.target_type == kind, BusinessQrCode.target_id == target_id
    ))
    if row is None:
        row = BusinessQrCode(target_type=kind, target_id=target_id, token=secrets.token_urlsafe(24))
        db.add(row)
        await db.commit()
        await db.refresh(row)
    value = f"/api/v1/business/qr/scan/{row.token}"
    target = await _scan(db, row)
    return QrResponse(kind=kind, target_id=target_id, token=row.token, value=value, svg=_svg(value), label=target.label)


@router.get("/scan/{token}", response_model=ScanResponse)
async def scan(token: str, db: AsyncSession = Depends(get_db, scope="function")):
    if not token or len(token) > 80 or not token.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(404, "Unknown QR code")
    row = await db.scalar(select(BusinessQrCode).where(BusinessQrCode.token == token))
    if row is None:
        raise HTTPException(404, "Unknown QR code")
    return await _scan(db, row)


@router.post("/resolve", response_model=ScanResponse)
async def resolve(data: ResolveInput, db: AsyncSession = Depends(get_db, scope="function")):
    row = await db.scalar(select(BusinessQrCode).where(BusinessQrCode.token == data.token))
    if row is None:
        raise HTTPException(404, "Unknown QR code")
    return await _scan(db, row)


@router.get("/{kind}/{target_id}", response_model=QrResponse)
async def label(kind: str, target_id: int, db: AsyncSession = Depends(get_db, scope="function")):
    if target_id <= 0:
        raise HTTPException(422, "Invalid QR target")
    return await _make(db, kind, target_id)
