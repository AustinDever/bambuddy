"""Store adapters are exercised offline. No retailer credentials in CI."""

import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from backend.app.api.routes import filament_deals as routes
from backend.app.services import filament_deals as feed
from backend.app.services import filament_sources as sources
from backend.app.services.notification_service import notification_service

URL = "/api/v1/business/products/deals"
PRODUCT = "https://shop.polymaker.com/products/polymaker-petg-translucent"
SHOP = {
    "handle": "polymaker-petg-translucent",
    "variants": [{"id": 50551438245945, "available": True, "price": 1899, "title": "1.75mm / 1kg / Clear"}],
}


def page(currency="USD", price="18.99"):
    offer = {
        "url": PRODUCT + "?variant=50551438245945",
        "price": price,
        "priceCurrency": currency,
        "availability": "https://schema.org/InStock",
    }
    product = {"@type": "Product", "name": "PETG Translucent", "brand": "Polymaker", "offers": [offer]}
    return '<script type="application/ld+json">' + json.dumps(product) + "</script>"


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("PLA 4-pack (4 × 1 kg)", (4, 1000)),
        ("PETG 0.5 kg", (1, 500)),
        ("4KG total, 4 spools", (4, 1000)),
        ("10 rolls PLA 1kg each", (10, 1000)),
        ("PLA 2-pack 1kg", (None, None)),
        ("PLA", (None, None)),
        ("PLA mixed 1kg", (None, None)),
    ],
)
def test_sizes(text, result):
    assert sources.package(text, "") == result


def test_reject_incomplete_or_different_prices():
    for html in [page("CAD"), page(price="19.99"), "<html>unavailable</html>"]:
        with pytest.raises(ValueError):
            sources.product_page({}, PRODUCT, html, SHOP)


@pytest.mark.asyncio
async def test_discovery_requires_opt_in_and_respects_robots(monkeypatch):
    monkeypatch.setenv("BAMBUDDY_FILAMENT_FEED", "polymaker-us")
    monkeypatch.delenv("BAMBUDDY_FILAMENT_PRODUCTS", raising=False)
    monkeypatch.delenv("BAMBUDDY_FILAMENT_APPROVED", raising=False)
    get = AsyncMock(return_value="User-agent: *\nDisallow: /products/")
    monkeypatch.setattr(sources, "read", get)
    with pytest.raises(ValueError):
        await feed.download()
    get.assert_not_awaited()
    monkeypatch.setenv("BAMBUDDY_FILAMENT_APPROVED", "yes")
    with pytest.raises(ValueError):
        await feed.download()
    get.assert_awaited_once()


@pytest.mark.asyncio
async def test_discovery_same_path_for_manual_and_scheduled(async_client, db_session, monkeypatch):
    clock = datetime(2026, 12, 1)
    monkeypatch.setattr(routes, "now", lambda: clock)
    monkeypatch.setenv("BAMBUDDY_FILAMENT_FEED", "polymaker-us")
    monkeypatch.delenv("BAMBUDDY_FILAMENT_PRODUCTS", raising=False)
    monkeypatch.setenv("BAMBUDDY_FILAMENT_APPROVED", "yes")
    get = AsyncMock(side_effect=["", json.dumps(SHOP), page()] * 2)
    monkeypatch.setattr(sources, "read", get)
    assert (await async_client.post(URL + "/refresh")).status_code == 200
    first = (await async_client.get(URL)).json()["items"][0]
    assert (first["price"], first["per_kg"], first["color"], first["manual"]) == (1899, 1899, "Clear", False)
    clock += timedelta(hours=6)
    assert (await async_client.post(URL + "/refresh")).status_code == 429
    clock += timedelta(hours=18)
    await routes.refresh(db_session)
    items = (await async_client.get(URL)).json()["items"]
    assert len(items) == 1 and items[0]["id"] == first["id"]
    assert len(items[0]["history"]) == 2
    assert [c.args[1] for c in get.await_args_list] == [
        "https://shop.polymaker.com/robots.txt",
        PRODUCT + ".js",
        PRODUCT,
    ] * 2


def test_other_adapters():
    rows = {}
    sources.woo(
        rows,
        "https://example.org",
        {
            "id": 1,
            "name": "PLA Refill 1kg",
            "variation": "Blue",
            "permalink": "https://example.org/pla",
            "is_in_stock": True,
            "prices": {"price": "1299", "currency_code": "USD", "currency_minor_unit": 2},
        },
    )
    woo = next(iter(rows.values()))
    assert woo.refill and woo.rates()["per_kg"] == 1299
    sources.keepa(
        rows,
        [
            {
                "asin": "B000000000",
                "domainId": 1,
                "brand": "Example",
                "title": "PLA 1kg",
                "color": "Green",
                "csv": [[10, 2000, 11, -1], [10, 1650]],
            }
        ],
        ["B000000000"],
    )
    assert [(x.available, x.price) for x in rows.values()] == [(True, 1299), (False, 2000), (True, 1650)]
    with pytest.raises(ValueError):
        sources.keepa({}, [], ["B000000000"])


@pytest.mark.asyncio
async def test_verify_pack_and_new_low(async_client, monkeypatch):
    clock = datetime(2026, 12, 1)
    monkeypatch.setattr(routes, "now", lambda: clock)
    notify = AsyncMock()
    monkeypatch.setattr(notification_service, "on_app_message", notify)
    sample = {
        "store": "Example",
        "link": "https://example.org/p",
        "brand": "Example",
        "color": "White",
        "material": "PLA",
        "refill": False,
        "price": 2000,
    }
    response = await async_client.post(URL, json=sample)
    path = URL + "/" + str(response.json()["id"])
    item = (await async_client.get(URL)).json()["items"][0]
    verify = {"count": 2, "grams": 500, "checked": item["checked"]}
    assert (await async_client.post(path + "/verify", json=verify)).status_code == 200
    assert (await async_client.post(path + "/verify", json=verify)).status_code == 409
    watch = {"favorite": True, "target": 2100, "stock_limit": None}
    assert (await async_client.put(path + "/watch", json=watch)).status_code == 200
    for hours, price, calls in [(2, 1900, 1), (71, 1900, 2), (75, 1900, 2)]:
        clock += timedelta(hours=hours)
        payload = {"price": price, "shipping": None, "available": True}
        assert (await async_client.put(path + "/price", json=payload)).status_code == 200
        assert notify.await_count == calls


def test_null_guards():
    for schema, data in [
        (routes.Schedule, {"hours": None}),
        (routes.Price, {"price": None, "shipping": None, "available": True}),
        (routes.Watch, {"favorite": None, "target": None, "stock_limit": None}),
    ]:
        with pytest.raises(ValidationError):
            schema.model_validate(data)
    assert routes.Watch(favorite=True, target=None, stock_limit=None).target is None
