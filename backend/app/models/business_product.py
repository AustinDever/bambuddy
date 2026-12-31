"""Product catalog for the custom business module."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base


class BusinessProduct(Base):
    """A sellable product, independent of a print project or filament spool."""

    __tablename__ = "custom_business_products"
    __table_args__ = (
        CheckConstraint("price_cents >= 0", name="ck_custom_business_products_price_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # USD cents: None means no selling price set; zero is a genuine zero price.
    price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class BusinessCostDefaults(Base):
    """One set of optional shop-wide estimates in USD cents."""

    __tablename__ = "custom_business_cost_defaults"
    __table_args__ = (CheckConstraint("id = 1", name="ck_custom_cost_defaults_singleton"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    labor_hour_cents: Mapped[int | None] = mapped_column(Integer)
    wear_hour_cents: Mapped[int | None] = mapped_column(Integer)
    packaging_order_cents: Mapped[int | None] = mapped_column(Integer)


class BusinessProductFile(Base):
    """One file or plate needed to produce one unit of a product."""

    __tablename__ = "custom_business_product_files"
    __table_args__ = (
        UniqueConstraint("product_id", "file_id", "plate_index", name="uq_business_product_file_plate"),
        CheckConstraint("quantity > 0 AND plate_index >= -1", name="ck_business_product_file_values"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("custom_business_products.id", ondelete="CASCADE"))
    file_id: Mapped[int] = mapped_column(ForeignKey("library_files.id", ondelete="CASCADE"), index=True)
    # A non-null key keeps whole-file links unique on both SQLite and PostgreSQL.
    plate_index: Mapped[int] = mapped_column(Integer, default=-1)
    quantity: Mapped[int] = mapped_column(Integer)


class StockMovement(Base):
    """Append-only ledger. Only one writer can advance a given product revision."""

    __tablename__ = "custom_business_stock_movements"
    __table_args__ = (
        UniqueConstraint("product_id", "revision", name="uq_business_stock_revision"),
        CheckConstraint("balance >= 0 AND delta <> 0 AND revision > 0", name="ck_business_stock_values"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("custom_business_products.id"))
    revision: Mapped[int] = mapped_column(Integer)
    delta: Mapped[int] = mapped_column(Integer)
    balance: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(255))
    actor_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))


class ProductEstimate(Base):
    """One versioned set of validated calculator inputs per SKU."""

    __tablename__ = "custom_business_estimates"

    product_id: Mapped[int] = mapped_column(
        ForeignKey("custom_business_products.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    inputs_json: Mapped[str] = mapped_column(Text)


class ParcelTemplate(Base):
    """Reusable packed dimensions and weight in hundredths of inches and ounces."""

    __tablename__ = "custom_business_parcels"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    length: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    weight: Mapped[int] = mapped_column(Integer)
