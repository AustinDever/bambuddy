"""Validated inputs and responses for the custom business catalog."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.schemas.not_null import IgnoresNullForRequiredColumns


class BusinessProductIn(BaseModel):
    """Complete editable product data; money is represented in USD cents."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Z0-9][A-Z0-9._-]*$")
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10000)
    price_cents: int | None = Field(default=None, strict=True, ge=0, le=2147483647)
    active: bool = Field(default=True, strict=True)

    @field_validator("sku", mode="before")
    @classmethod
    def normalize_sku(cls, value: object) -> object:
        # Canonicalize ASCII SKUs to make uniqueness independent of case.
        if isinstance(value, str) and value.strip().isascii():
            return value.strip().upper()
        return value


class BusinessProductResponse(BusinessProductIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class CostDefaults(IgnoresNullForRequiredColumns):
    """Require every field on replacement. Null clears a prior estimate."""

    __orm_table__ = "custom_business_cost_defaults"
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    labor_hour_cents: int | None = Field(strict=True, ge=0, le=2147483647)
    wear_hour_cents: int | None = Field(strict=True, ge=0, le=2147483647)
    packaging_order_cents: int | None = Field(strict=True, ge=0, le=2147483647)


class ProductFileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: int = Field(strict=True, gt=0, le=2147483647)
    plate_index: int | None = Field(default=None, strict=True, ge=0, le=2147483647)
    quantity: int = Field(strict=True, gt=0, le=2147483647)


class ProductFileResponse(ProductFileIn):
    id: int
    filename: str


class StockAdjustment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_revision: int = Field(strict=True, ge=0, lt=2147483647)
    delta: int = Field(strict=True, ge=-2147483647, le=2147483647)
    reason: str = Field(min_length=1, max_length=255)

    @field_validator("delta")
    @classmethod
    def nonzero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("Enter a nonzero adjustment")
        return value


class MovementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision: int
    delta: int
    balance: int
    reason: str
    actor_id: int | None
    created_at: datetime


class StockResponse(BaseModel):
    balance: int
    revision: int
    movements: list[MovementResponse]


class EstimateInputs(BaseModel):
    """Scaled integers only. Null overrides inherit the current shop rate."""

    model_config = ConfigDict(extra="forbid", strict=True)

    grams: int = Field(ge=0, le=1000000)
    kg_cents: int = Field(ge=0, le=10000000)
    print_minutes: int = Field(gt=0, le=1000000)
    watts: int = Field(ge=0, le=100000)
    kwh_mills: int = Field(ge=0, le=100000)
    labor_minutes: int = Field(ge=0, le=1000000)
    labor_hour_cents: int | None = Field(ge=0, le=2147483647)
    wear_hour_cents: int | None = Field(ge=0, le=2147483647)
    packaging_order_cents: int | None = Field(ge=0, le=2147483647)
    other_cents: int = Field(ge=0, le=2147483647)
    freight_cents: int = Field(ge=0, le=2147483647)
    shipping_cents: int = Field(ge=0, le=2147483647)
    marketplace: str = Field(pattern=r"^(direct|etsy|ebay|other)$")
    fee_bps: int = Field(ge=0, lt=10000)
    fixed_cents: int = Field(ge=0, le=2147483647)
    reserve_bps: int = Field(ge=0, lt=10000)
    margin_bps: int = Field(ge=0, lt=10000)


class EstimateRecord(IgnoresNullForRequiredColumns):
    __orm_table__ = "custom_business_estimates"
    model_config = ConfigDict(extra="forbid", strict=True)

    revision: int = Field(ge=0, lt=2147483647)
    inputs: EstimateInputs
