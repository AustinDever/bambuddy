"""Persistent filament listings, feed schedule and idempotent stock receipts."""

from datetime import datetime

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base
from backend.app.services.filament_deals import now


class Deal(Base):
    __tablename__ = "custom_filament_deals"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    offer: Mapped[dict] = mapped_column(JSON)
    checked: Mapped[datetime]
    history: Mapped[list] = mapped_column(JSON, default=list)
    low: Mapped[int | None]
    favorite: Mapped[bool] = mapped_column(default=False)
    target: Mapped[int | None]
    stock_limit: Mapped[int | None]
    alerted: Mapped[bool] = mapped_column(default=False)
    missing: Mapped[bool] = mapped_column(default=False)


class Refresh(Base):
    __tablename__ = "custom_filament_refresh"

    id: Mapped[int] = mapped_column(primary_key=True)
    hours: Mapped[int] = mapped_column(default=12)
    attempted: Mapped[datetime | None]
    failures: Mapped[int] = mapped_column(default=0)
    retry_after: Mapped[datetime | None]
    failed: Mapped[bool] = mapped_column(default=False)


class Receipt(Base):
    __tablename__ = "custom_filament_receipts"

    key: Mapped[str] = mapped_column(String(36), primary_key=True)
    deal_id: Mapped[int]
    quantity: Mapped[int]
    total_cents: Mapped[int]
    created: Mapped[datetime] = mapped_column(default=now)
