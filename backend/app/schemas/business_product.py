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
