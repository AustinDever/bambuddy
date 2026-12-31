import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from backend.app.api.routes import filament_deals as routes
from backend.app.models.spool import Spool
from backend.app.services import filament_deals as feed
from backend.app.services.notification_service import notification_service

URL = "/api/v1/business/products/deals"
SAMPLE = {
    "store": "Example",
    "link": "https://example.invalid/item",
    "brand": "Sample",
    "color": "Black",
    "material": "PLA",
    "refill": False,
    "count": 2,
    "grams": 500,
    "price": 1999,
    "shipping": 100,
}
TSV = (
    b"id\tstore\tlink\tbrand\tmaterial\tcolor\trefill\tprice\tavailability\tspools\tgrams_per_spool\tpack_shipping\n"
    b"abc\tExample\thttps://example.invalid/item\tSample\tPLA\tBlack\tno\t19.99 USD\tin_stock\t2\t500\t1.00 USD\n"
)


def test_us_feed_and_invalid_offers():
    offer = feed.parse_feed(TSV)["abc"]
    assert offer == feed.Offer(**SAMPLE)
    assert offer.rates() == {"per_spool": 1050, "per_kg": 2099}
    for bad in (TSV.replace(b"USD", b"EUR"), TSV.replace(b"19.99", b"1.995"), TSV + TSV.splitlines()[1]):
        with pytest.raises(ValueError):
            feed.parse_feed(bad)
    for change in ({"link": "javascript:alert(1)"}, {"count": 0}, {"price": 0.1}, {"shipping": -1}):
        with pytest.raises(ValidationError):
            feed.Offer(**(SAMPLE | change))
    partial = feed.Offer(**(SAMPLE | {"shipping": None, "count": None}))
    assert partial.rates() == {"per_spool": None, "per_kg": None}


def test_category_uses_net_weight_sale_price_and_stock():
    product = {
        "product_name": "PLA Filament for 3D Printers - 1.75mm Diameter - Black - 1KG",
        "product_id": 2060,
        "product_url": "https://www.adafruit.com/product/2060",
        "product_stock": "out of stock",
        "product_price": "$25.00",
        "product_sale_price": "$20.00",
        "product_shipping_weight": 1350,
    }
    item = feed.adafruit_pla(json.dumps({"products": [product]}))["adafruit-2060"]
    assert (item.price, item.grams, item.available, item.shipping) == (2000, 1000, False, None)


def test_daily_history_staleness_and_pack_identity():
    row = routes.Deal(id=1)
    stamp = datetime(2026, 10, 1)
    for days, price in [(90, 500), (60, 1000), (30, 1500), (0, 1700), (0, 2000)]:
        routes.record(row, feed.Offer(**(SAMPLE | {"price": price})), stamp - timedelta(days=days))
    view = routes.present(row, stamp)
    assert view["averages"] == {30: 2100, 60: 1850, 90: 1600}
    assert view["low"] == 600
    assert len(view["history"]) == 4
    assert routes.stale(row, stamp + timedelta(hours=49))
    with pytest.raises(ValueError):
        routes.record(row, feed.Offer(**(SAMPLE | {"grams": 750})), stamp)


@pytest.mark.asyncio
async def test_feed_refresh_is_bounded_and_preserves_prices(async_client, monkeypatch):
    monkeypatch.setenv("BAMBUDDY_FILAMENT_FEED", "https://example.invalid/prices")
    clock = datetime(2026, 10, 1)
    monkeypatch.setattr(routes, "now", lambda: clock)
    download = AsyncMock(return_value=feed.parse_feed(TSV))
    monkeypatch.setattr(feed, "download", download)
    assert (await async_client.put(URL + "/schedule", json={"hours": 0})).status_code == 422
    assert (await async_client.put(URL + "/schedule", json={"hours": 6})).status_code == 200
    assert (await async_client.post(URL + "/refresh")).status_code == 200
    assert (await async_client.post(URL + "/refresh")).status_code == 429
    download.assert_awaited_once()
    before = (await async_client.get(URL)).json()
    assert before["hours"] == 6 and not before["items"][0]["manual"]
    clock += timedelta(hours=7)
    download.side_effect = feed.Unavailable("3600")
    assert (await async_client.post(URL + "/refresh")).status_code == 502
    after = (await async_client.get(URL)).json()
    assert after["failed"] and before["items"] == after["items"]


@pytest.mark.asyncio
async def test_price_threshold_and_deduplication(async_client, monkeypatch):
    notify = AsyncMock()
    monkeypatch.setattr(notification_service, "on_app_message", notify)
    item = (await async_client.post(URL, json=SAMPLE)).json()
    path = f"{URL}/{item['id']}"
    watch = {"favorite": True, "target": 2100, "stock_limit": 0}
    for _ in range(2):
        assert (await async_client.put(path + "/watch", json=watch)).status_code == 200
    notify.assert_awaited_once()
    for price in (2500, 1900, 1800):
        response = await async_client.put(path + "/price", json={"price": price, "shipping": 100, "available": True})
        assert response.status_code == 200
    assert notify.await_count == 2
    assert (await async_client.get(URL)).json()["items"][0]["favorite"]


@pytest.mark.asyncio
async def test_receipt_requires_confirmation_and_resists_replay(async_client, db_session, monkeypatch):
    notify = AsyncMock()
    monkeypatch.setattr(notification_service, "on_app_message", notify)
    item = (await async_client.post(URL, json=SAMPLE)).json()
    path = f"{URL}/{item['id']}"
    data = {"quantity": 2, "total_cents": 2579, "key": str(uuid4()), "confirmed": False}
    assert (await async_client.post(path + "/receive", json=data)).status_code == 422
    data["confirmed"] = True
    result = await async_client.post(path + "/receive", json=data)
    assert result.status_code == 200, result.text
    assert (await async_client.post(path + "/receive", json=data)).status_code == 409
    spools = (await db_session.scalars(select(Spool).where(Spool.brand == "Sample"))).all()
    assert len(spools) == 2
    assert all(spool.cost_per_kg == pytest.approx(25.79) and spool.label_weight == 500 for spool in spools)
    watch = {"favorite": False, "target": 2200, "stock_limit": 999}
    assert (await async_client.put(path + "/watch", json=watch)).status_code == 200
    notify.assert_not_awaited()
    watch["stock_limit"] = 1000
    assert (await async_client.put(path + "/watch", json=watch)).status_code == 200
    notify.assert_awaited_once()


@pytest.mark.asyncio
async def test_authorized_download_uses_only_configured_feed(monkeypatch):
    import httpx

    calls = []

    def serve(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=TSV)

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(serve), **kwargs))
    monkeypatch.setenv("BAMBUDDY_FILAMENT_FEED", "adafruit-pla")
    monkeypatch.delenv("BAMBUDDY_ADAFRUIT_APPROVED", raising=False)
    with pytest.raises(ValueError):
        await feed.download()
    monkeypatch.setenv("BAMBUDDY_FILAMENT_FEED", "https://example.invalid/prices")
    assert (await feed.download())["abc"].price == 1999
    assert calls == ["https://example.invalid/prices"]


@pytest.mark.asyncio
async def test_admin_gate(async_client, monkeypatch):
    from backend.app.core import auth

    monkeypatch.setattr(auth, "is_auth_enabled", AsyncMock(return_value=True))
    assert (await async_client.get(URL)).status_code in (401, 403)
    assert (await async_client.post(URL, json=SAMPLE)).status_code in (401, 403)
