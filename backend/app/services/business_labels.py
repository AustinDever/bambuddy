"""EasyPost shipment adapter. Only buy() may request postage."""

import os
import re
from urllib.parse import urlsplit

import httpx
from pydantic import Field

from backend.app.services.business_shipping import Address, Parcel, origin, parse_rates


class Destination(Address):
    name: str = Field(min_length=1, max_length=150)
    street2: str = Field(default="", max_length=100)


class Unavailable(Exception):
    pass


def configured():
    return origin() is not None and bool(os.getenv("BAMBUDDY_SHIP_NAME", "").strip())


def purchases_enabled():
    return os.getenv("BAMBUDDY_BUY_POSTAGE") == "1"


async def call(path: str, body: dict | None = None):
    key = os.getenv("EASYPOST_API_KEY", "").strip()
    if not key:
        raise Unavailable
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False) as client:
            response = await client.request(
                "GET" if body is None else "POST", "https://api.easypost.com/v2/shipments" + path,
                auth=(key, ""), json=body,
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise Unavailable
            return result
    except (httpx.HTTPError, ValueError) as exc:
        raise Unavailable from exc


async def prepare(destination: Destination, parcel: Parcel):
    sender = origin()
    if not configured() or not sender:
        raise Unavailable
    shipment = {
        "from_address": {**sender.model_dump(), "country": "US", "name": os.environ["BAMBUDDY_SHIP_NAME"].strip()},
        "to_address": {**destination.model_dump(), "country": "US"},
        "parcel": {k: f"{v / 100:.2f}" for k, v in parcel.model_dump().items()},
        "options": {"label_format": "PDF"},
    }
    response = await call("", {"shipment": shipment})
    sid, mode = response.get("id"), response.get("mode")
    if not re.fullmatch(r"shp_[a-zA-Z0-9]+", str(sid)) or mode not in ("production", "test"):
        raise Unavailable
    rates = []
    rows = response.get("rates")
    if not isinstance(rows, list):
        raise Unavailable
    for row in rows:
        parsed = parse_rates({"rates": [row]})
        if parsed and parsed[0].mode == mode and re.fullmatch(r"rate_[a-zA-Z0-9]+", str(row.get("id"))):
            rates.append({**parsed[0].model_dump(), "id": row["id"]})
    if not rates:
        raise Unavailable
    return {"sid": sid, "mode": mode, "rates": sorted(rates, key=lambda r: r["cents"])[:50],
            "destination": destination.model_dump(), "parcel": parcel.model_dump()}


def receipt(result: dict, pending: dict):
    selected = result.get("selected_rate")
    if (result.get("id") != pending["sid"] or result.get("mode") != "production"
            or not isinstance(selected, dict) or selected.get("id") != pending["rate"]["id"]):
        raise Unavailable
    rates = parse_rates({"rates": [selected]})
    if not rates or rates[0].mode != "production":
        raise Unavailable
    label = result.get("postage_label")
    tracking = result.get("tracking_code")
    if not isinstance(label, dict) or not isinstance(tracking, str) or not tracking:
        raise Unavailable
    url = label.get("label_pdf_url") or label.get("label_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise Unavailable
    try:
        host = urlsplit(url).hostname or ""
    except ValueError as exc:
        raise Unavailable from exc
    if not (host.endswith(".easypost.com") or re.fullmatch(r"easypost-files\.s3[.a-z0-9-]*\.amazonaws\.com", host)):
        raise Unavailable
    return {"source": "EasyPost", "tracking": tracking, "actual": rates[0].cents,
            "carrier": rates[0].carrier, "service": rates[0].service, "url": url,
            "status": str(result.get("status") or "unknown")[:50], "sid": pending["sid"], "rate": pending["rate"]}


async def buy(pending: dict):
    if not purchases_enabled() or pending["rate"]["mode"] != "production":
        raise Unavailable
    result = await call("/" + pending["sid"] + "/buy", {"rate": {"id": pending["rate"]["id"]}})
    return receipt(result, pending)


async def refresh(pending: dict):
    return receipt(await call("/" + pending["sid"]), pending)
