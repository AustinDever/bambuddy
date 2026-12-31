"""US parcel estimates only. Never create shipments, purchase labels or store addresses."""

import os
import re
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

Dimension = Annotated[int, Field(gt=0, le=20000)]


class Parcel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    length: Dimension
    width: Dimension
    height: Dimension
    weight: int = Field(gt=0, le=240000)


class TemplateIn(Parcel):
    name: str = Field(min_length=1, max_length=80)


class TemplateOut(TemplateIn):
    model_config = ConfigDict(from_attributes=True)

    id: int


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    street1: str = Field(min_length=1, max_length=100)
    city: str = Field(min_length=1, max_length=80)
    state: str = Field(pattern=r"^[A-Z]{2}$")
    zip: str = Field(pattern=r"^[0-9]{5}(-[0-9]{4})?$")
    residential: bool = False


class QuoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    parcel: Parcel
    destination: Address


class Rate(BaseModel):
    carrier: str
    service: str
    cents: int
    days: int | None
    mode: str


class QuoteUnavailable(Exception):
    """Return only a generic error to the caller."""


def origin() -> Address | None:
    if not os.getenv("EASYPOST_API_KEY", "").strip():
        return None
    try:
        return Address.model_validate_json(os.getenv("BAMBUDDY_SHIP_FROM", ""))
    except ValidationError:
        return None


def parse_rates(data: object) -> list[Rate]:
    rows = data.get("rates") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise QuoteUnavailable
    results = []
    for row in rows:
        if not isinstance(row, dict) or row.get("currency") != "USD":
            continue
        carrier, service, amount = row.get("carrier"), row.get("service"), row.get("rate")
        if not all(isinstance(value, str) and 0 < len(value.strip()) <= 100 for value in (carrier, service)):
            continue
        if not isinstance(amount, str) or not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", amount):
            continue
        dollars, _, fraction = amount.partition(".")
        cents = int(dollars) * 100 + int(fraction.ljust(2, "0"))
        days = row.get("delivery_days")
        mode = row.get("mode")
        if cents > 0 and mode in ("test", "production"):
            results.append(
                Rate(
                    carrier=carrier,
                    service=service,
                    cents=cents,
                    days=days if type(days) is int and 0 <= days <= 365 else None,
                    mode=mode,
                )
            )
    return sorted(results, key=lambda rate: (rate.cents, rate.carrier, rate.service))


async def quote(request: QuoteRequest, sender: Address) -> list[Rate]:
    shipment = {
        "from_address": {**sender.model_dump(), "country": "US"},
        "to_address": {**request.destination.model_dump(), "country": "US"},
        "parcel": {key: f"{value / 100:.2f}" for key, value in request.parcel.model_dump().items()},
    }
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=False, trust_env=False) as client:
            response = await client.post(
                "https://api.easypost.com/beta/rates",
                auth=(os.environ["EASYPOST_API_KEY"].strip(), ""),
                json={"shipment": shipment},
            )
            if response.status_code != 200:
                raise QuoteUnavailable
            return parse_rates(response.json())
    except (ValueError, httpx.HTTPError) as exc:
        raise QuoteUnavailable from exc
