"""Read operator-approved prices. Never fetch a listing supplied by a client."""

import csv
import io
import json
import os
import re
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def rounded(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


class Offer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    store: str = Field(min_length=1, max_length=80)
    link: str = Field(max_length=1024)
    brand: str = Field(min_length=1, max_length=100)
    material: str = Field(min_length=1, max_length=50)
    color: str = Field(min_length=1, max_length=100)
    refill: bool
    grams: int | None = Field(default=None, ge=1, le=50000)
    count: int | None = Field(default=None, ge=1, le=1000)
    price: int = Field(ge=1, le=10000000)
    shipping: int | None = Field(default=None, ge=0, le=10000000)
    available: bool = True

    @field_validator("link")
    @classmethod
    def product_link(cls, value):
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or "\\" in value
            or any(c.isspace() or ord(c) < 32 for c in value)
        ):
            raise ValueError("Use a public HTTPS product link")
        return value

    @model_validator(mode="after")
    def check_names(self):
        if any(not s.isprintable() for s in (self.store, self.brand, self.material, self.color)):
            raise ValueError("Invalid listing name")
        return self

    def rates(self):
        total = self.price + (self.shipping or 0)
        return {
            "per_spool": rounded(total, self.count) if self.count else None,
            "per_kg": rounded(total * 1000, self.count * self.grams) if self.count and self.grams else None,
        }


def cents(value: str):
    if not re.fullmatch(r"\d{1,6}(?:\.\d{1,2})? USD", value):
        raise ValueError("Expected USD price")
    return int(Decimal(value[:-4]) * 100)


def parse_feed(content: bytes):
    """Require a complete snapshot with explicit spool metadata, never infer from titles."""
    rows = csv.DictReader(io.StringIO(content.decode("utf-8-sig")), delimiter="\t", strict=True)
    result = {}
    for row in rows:
        key = row["id"].strip()
        if not key or len(key) > 100 or key in result or len(result) >= 500 or None in row:
            raise ValueError("Invalid or duplicate feed ID")
        availability = row["availability"].replace("_", " ")
        if availability not in ("in stock", "out of stock"):
            raise ValueError("Unsupported availability")
        result[key] = Offer(
            store=row["store"],
            link=row["link"],
            brand=row["brand"],
            color=row["color"],
            material=row["material"],
            refill={"yes": True, "no": False}[row["refill"]],
            price=cents(row["price"]),
            available=availability == "in stock",
            count=int(row["spools"]) if row.get("spools") else None,
            grams=int(row["grams_per_spool"]) if row.get("grams_per_spool") else None,
            shipping=cents(row["pack_shipping"]) if row.get("pack_shipping") else None,
        )
    if not result:
        raise ValueError("Empty feed")
    return result


class Unavailable(Exception):
    def __init__(self, retry):
        self.until = None
        if retry:
            try:
                if retry.isdigit():
                    from datetime import timedelta

                    self.until = now() + timedelta(seconds=int(retry))
                else:
                    self.until = parsedate_to_datetime(retry).astimezone(UTC).replace(tzinfo=None)
            except (ValueError, TypeError, OverflowError):
                self.until = None


def adafruit_pla(content):
    """Category 785. Accept explicit, single-spool 1.75 mm listings only."""
    products = json.loads(content)["products"]
    offers = {}
    for product in products:
        name = product["product_name"]
        match = re.fullmatch(r"PLA Filament for 3D Printers - 1[.]75mm Diameter - ([^-]+) - (\d+)\s*(kg|g)", name, re.I)
        if not match:
            continue
        color, weight, unit = match.groups()
        price = product.get("product_sale_price") or product["product_price"]
        link = product["product_url"]
        if urlsplit(link).hostname not in ("www.adafruit.com", "adafruit.com"):
            raise ValueError("Unexpected product host")
        offers["adafruit-" + str(int(product["product_id"]))] = Offer(
            store="Adafruit",
            brand=product.get("product_manufacturer") or "Adafruit",
            material="PLA",
            color=color,
            link=link,
            count=1,
            refill=False,
            grams=int(weight) * (1000 if unit.lower() == "kg" else 1),
            price=cents(price.removeprefix("$") + " USD"),
            available=product["product_stock"].strip().casefold() == "in stock",
        )
    if not offers:
        raise ValueError("No supported PLA listings")
    return offers


def provider():
    name = os.getenv("BAMBUDDY_FILAMENT_FEED")
    return {
        "polymaker-us": "Polymaker US",
        "shopify-us": "Shopify US",
        "woocommerce-us": "WooCommerce US",
        "jsonld-us": "Product JSON-LD",
        "keepa-us": "Keepa · Amazon US",
        "adafruit-pla": "Adafruit",
    }.get(name, "TSV" if name else None)


def configured():
    return bool(os.getenv("BAMBUDDY_FILAMENT_FEED"))


async def download():
    # Only the deployment operator can set this URL. Do not forward cookies,
    # follow redirects or interpolate a user-supplied search or product URL.
    from backend.app.api.routes._url_safety import assert_safe_lan_service_url

    url = os.environ["BAMBUDDY_FILAMENT_FEED"]
    if url in {"polymaker-us", "shopify-us", "woocommerce-us", "jsonld-us", "keepa-us"}:
        from backend.app.services.filament_sources import discover

        term = os.getenv("BAMBUDDY_FILAMENT_SEARCH", "").strip()
        if term and os.getenv("BAMBUDDY_FILAMENT_PRODUCTS"):
            raise ValueError("Choose either a keyword search or a product selection")
        offers = await discover(url, term=term or None)
        if not offers:
            raise ValueError("No matching offers. Keep previous observations.")
        return offers
    headers = {"Accept-Encoding": "identity"}
    adafruit = url == "adafruit-pla"
    if adafruit:
        if os.getenv("BAMBUDDY_ADAFRUIT_APPROVED") != "yes":
            raise ValueError("Permission required")
        url = "https://www.adafruit.com/api/category/785"
        headers["User-Agent"] = "Bambuddy-Filament-Deals/1.0 (" + os.environ["BAMBUDDY_FEED_CONTACT"] + ")"
    assert_safe_lan_service_url(url, label="Filament feed")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.username is not None or parsed.query or parsed.fragment:
        raise ValueError("Expected a credential-free HTTPS feed")
    data = bytearray()
    async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False) as client:
        async with client.stream("GET", url, headers=headers) as response:
            if response.status_code != 200 or response.headers.get("content-encoding", "identity") != "identity":
                raise Unavailable(response.headers.get("retry-after"))
            async for chunk in response.aiter_bytes(65536):
                data.extend(chunk)
                if len(data) > 2_000_000:
                    raise ValueError("Oversize feed")
    return adafruit_pla(bytes(data)) if adafruit else parse_feed(bytes(data))
