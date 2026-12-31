"""API regression tests for the custom business catalog."""

from zipfile import ZipFile

import pytest

from backend.app.core.auth import create_access_token
from backend.app.models.library import LibraryFile
from backend.app.models.settings import Settings
from backend.app.models.user import User

BASE = "/api/v1/business/products"
DEFAULTS = f"{BASE}/defaults"
COSTS = {"labor_hour_cents": 2250, "wear_hour_cents": 0, "packaging_order_cents": None}
PRODUCT = {"sku": "socket-001", "name": "Socket holder", "description": "Packout insert", "price_cents": 2499}


@pytest.mark.asyncio
async def test_product_lifecycle(async_client):
    created = await async_client.post(BASE, json=PRODUCT)
    assert created.status_code == 201, created.text
    product = created.json()
    product_id = product["id"]
    assert product["sku"] == "SOCKET-001"
    assert product["price_cents"] == 2499
    assert product["active"] is True
    listed = await async_client.get(BASE)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [product_id]

    changed = await async_client.put(
        f"{BASE}/{product_id}", json={**PRODUCT, "name": "Metric socket holder", "price_cents": 0}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["price_cents"] == 0
    detail = await async_client.get(f"{BASE}/{product_id}")
    assert detail.json()["name"] == "Metric socket holder"

    archived = await async_client.put(f"{BASE}/{product_id}", json={**PRODUCT, "active": False})
    assert archived.status_code == 200
    assert (await async_client.get(BASE)).json() == []
    assert (await async_client.get(BASE, params={"include_archived": True})).json()[0]["id"] == product_id

    restored = await async_client.put(f"{BASE}/{product_id}", json={**PRODUCT, "price_cents": None})
    assert restored.status_code == 200
    assert restored.json()["active"] is True
    assert restored.json()["price_cents"] is None


@pytest.mark.asyncio
async def test_duplicate_sku_and_missing_product(async_client):
    assert (await async_client.post(BASE, json=PRODUCT)).status_code == 201
    duplicate = await async_client.post(BASE, json={**PRODUCT, "sku": "  Socket-001  "})
    assert duplicate.status_code == 409
    second = await async_client.post(BASE, json={**PRODUCT, "sku": "socket-002"})
    assert second.status_code == 201
    collision = await async_client.put(f"{BASE}/{second.json()['id']}", json=PRODUCT)
    assert collision.status_code == 409
    assert (await async_client.get(f"{BASE}/{second.json()['id']}")).json()["sku"] == "SOCKET-002"
    assert (await async_client.get(f"{BASE}/999999")).status_code == 404
    assert (await async_client.put(f"{BASE}/999999", json=PRODUCT)).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        {"sku": ""},
        {"sku": "invalid / sku"},
        {"name": "  "},
        {"price_cents": -1},
        {"price_cents": 2.5},
        {"price_cents": "100"},
        {"price_cents": 2147483648},
        {"unexpected": True},
    ],
)
async def test_validation(async_client, invalid):
    response = await async_client.post(BASE, json={**PRODUCT, **invalid})
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["sku", "name", "active"])
async def test_replace_rejects_null_required_fields(async_client, field):
    created = await async_client.post(BASE, json=PRODUCT)
    assert created.status_code == 201, created.text
    product_id = created.json()["id"]

    response = await async_client.put(f"{BASE}/{product_id}", json={**PRODUCT, field: None})
    assert response.status_code == 422, response.text

    # The rejected replacement must not alter the saved row.
    detail = await async_client.get(f"{BASE}/{product_id}")
    assert detail.status_code == 200
    assert detail.json() == created.json()


@pytest.mark.asyncio
async def test_access_requires_admin_when_auth_enabled(async_client, db_session):
    db_session.add_all(
        [
            Settings(key="auth_enabled", value="true"),
            User(username="catalog-admin", role="admin"),
            User(username="catalog-reader", role="user"),
        ]
    )
    await db_session.commit()

    assert (await async_client.get(BASE)).status_code == 401
    assert (await async_client.get(BASE, headers={"X-API-Key": "bb_not-an-admin"})).status_code == 403
    assert (await async_client.get(f"{BASE}/1/files")).status_code == 401
    reader = create_access_token({"sub": "catalog-reader"})
    assert (await async_client.get(BASE, headers={"Authorization": f"Bearer {reader}"})).status_code == 403
    assert (await async_client.get(DEFAULTS)).status_code == 401
    denied = await async_client.put(DEFAULTS, json=COSTS, headers={"Authorization": f"Bearer {reader}"})
    assert denied.status_code == 403
    admin = create_access_token({"sub": "catalog-admin"})
    headers = {"Authorization": f"Bearer {admin}"}
    assert (await async_client.put(DEFAULTS, json=COSTS, headers=headers)).status_code == 200
    created = await async_client.post(BASE, json=PRODUCT, headers=headers)
    assert created.status_code == 201
    stock = f"{BASE}/{created.json()['id']}/stock"
    data = {"delta": 3, "expected_revision": 0, "reason": "Opening count"}
    assert (await async_client.get(stock)).status_code == 401
    other = {"Authorization": f"Bearer {reader}"}
    assert (await async_client.post(stock, json=data, headers=other)).status_code == 403
    move = await async_client.post(stock, json=data, headers=headers)
    assert move.status_code == 201, move.text
    assert move.json()["actor_id"] is not None
    assert (await async_client.get(BASE, headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_catalog_search_and_pagination(async_client):
    for product in (
        PRODUCT,
        {**PRODUCT, "sku": "wrench-001", "name": "Wrench holder", "description": "Tool tray"},
        {**PRODUCT, "sku": "wrench-002", "name": "Archived wrench", "active": False},
    ):
        response = await async_client.post(BASE, json=product)
        assert response.status_code == 201, response.text

    found = await async_client.get(BASE, params={"search": "WRENCH"})
    assert [item["sku"] for item in found.json()] == ["WRENCH-001"]
    found = await async_client.get(BASE, params={"search": "tool tray"})
    assert [item["sku"] for item in found.json()] == ["WRENCH-001"]

    found = await async_client.get(BASE, params={"search": "wrench", "include_archived": True, "limit": 1, "offset": 1})
    assert [item["sku"] for item in found.json()] == ["WRENCH-002"]
    found = await async_client.get(BASE, params={"search": "%"})
    assert found.json() == []


@pytest.mark.asyncio
async def test_cost_defaults_round_trip_and_clear(async_client):
    assert (await async_client.get(DEFAULTS)).json() == dict.fromkeys(COSTS)
    assert (await async_client.put(DEFAULTS, json=COSTS)).status_code == 200
    assert (await async_client.get(DEFAULTS)).json() == COSTS
    changed = {**COSTS, "labor_hour_cents": None, "packaging_order_cents": 125}
    assert (await async_client.put(DEFAULTS, json=changed)).status_code == 200
    assert (await async_client.get(DEFAULTS)).json() == changed
    assert (await async_client.get(BASE)).json() == []


@pytest.mark.asyncio
async def test_invalid_defaults_preserve_estimates(async_client):
    assert (await async_client.put(DEFAULTS, json=COSTS)).status_code == 200
    for bad in (-1, 0.5, True, "50", 2147483648):
        response = await async_client.put(DEFAULTS, json={**COSTS, "wear_hour_cents": bad})
        assert response.status_code == 422
    assert (await async_client.put(DEFAULTS, json={})).status_code == 422
    assert (await async_client.put(DEFAULTS, json={**COSTS, "extra": 1})).status_code == 422
    assert (await async_client.get(DEFAULTS)).json() == COSTS


@pytest.mark.asyncio
async def test_product_files(async_client, db_session, tmp_path):
    path = tmp_path / "holder.3mf"
    with ZipFile(path, "w") as archive:
        archive.writestr("Metadata/plate_2.json", "{}")
    file = LibraryFile(filename=path.name, file_path=str(path), file_type="3mf", file_size=path.stat().st_size)
    db_session.add(file)
    await db_session.flush()
    file_id = file.id
    await db_session.commit()
    product = (await async_client.post(BASE, json=PRODUCT)).json()
    url = f"{BASE}/{product['id']}/files"
    choices = f"{BASE}/{product['id']}/choices"
    assert (await async_client.get(choices, params={"search": "HOLDER"})).json() == [
        {"id": file_id, "filename": path.name}
    ]
    assert (await async_client.get(choices, params={"search": "%"})).json() == []
    payload = {"file_id": file_id, "quantity": 2}
    for quantity in (0, -1, True, 1.5):
        assert (await async_client.post(url, json={**payload, "quantity": quantity})).status_code == 422
    assert (await async_client.post(url, json={**payload, "file_id": file_id + 10000})).status_code == 404
    assert (await async_client.post(url, json={**payload, "plate_index": 9})).status_code == 422
    whole = await async_client.post(url, json=payload)
    assert whole.status_code == 201, whole.text
    assert whole.json()["plate_index"] is None
    assert (await async_client.post(url, json=payload)).status_code == 409
    plate = await async_client.post(url, json={**payload, "plate_index": 2})
    assert plate.status_code == 201, plate.text
    assert plate.json() == {**payload, "plate_index": 2, "filename": path.name, "id": plate.json()["id"]}
    assert (await async_client.get(url)).json() == [whole.json(), plate.json()]
    link_id = whole.json()["id"]
    assert (await async_client.delete(f"{BASE}/{product['id'] + 1}/files/{link_id}")).status_code == 404
    assert (await async_client.delete(f"{url}/{link_id}")).status_code == 204
    assert (await async_client.get(url)).json() == [plate.json()]


@pytest.mark.asyncio
async def test_finished_stock_ledger(async_client):
    product = (await async_client.post(BASE, json=PRODUCT)).json()
    url = f"{BASE}/{product['id']}"
    stock = f"{url}/stock"
    empty = {"revision": 0, "balance": 0, "movements": []}
    assert (await async_client.get(stock)).json() == empty
    assert (await async_client.get(f"{BASE}/999999/stock")).status_code == 404
    data = {"delta": 5, "expected_revision": 0, "reason": "  Initial count  "}
    for bad in (0, -1, 1.5, True, "4", 2147483648):
        assert (await async_client.post(stock, json={**data, "delta": bad})).status_code == 422
    assert (await async_client.post(stock, json={**data, "reason": " "})).status_code == 422
    first = await async_client.post(stock, json=data)
    assert first.status_code == 201, first.text
    assert first.json()["reason"] == "Initial count"
    assert first.json()["actor_id"] is None
    assert (await async_client.post(stock, json=data)).status_code == 409
    removal = {"delta": -6, "expected_revision": 1, "reason": "Damaged"}
    assert (await async_client.post(stock, json=removal)).status_code == 422
    second = await async_client.post(stock, json={**removal, "delta": -2})
    assert second.status_code == 201
    assert (await async_client.get(stock)).json() == {
        "revision": 2, "balance": 3, "movements": [second.json(), first.json()]
    }
    page = (await async_client.get(stock, params={"before": 2})).json()
    assert page["movements"] == [first.json()]
    assert page["balance"] == 3
    other = (await async_client.post(BASE, json={**PRODUCT, "sku": "other"})).json()
    assert (await async_client.get(f"{BASE}/{other['id']}/stock")).json() == empty
    assert (await async_client.put(url, json={**PRODUCT, "active": False})).status_code == 200
    assert (await async_client.post(stock, json={**data, "expected_revision": 2})).status_code == 409
    assert (await async_client.get(stock)).json()["balance"] == 3


@pytest.mark.asyncio
async def test_estimate_revision_and_validation(async_client):
    product = (await async_client.post(BASE, json=PRODUCT)).json()
    url = f"{BASE}/{product['id']}/estimate"
    assert (await async_client.get(url)).json() is None
    inputs = {
        **COSTS,
        "grams": 100,
        "kg_cents": 2000,
        "print_minutes": 120,
        "watts": 100,
        "kwh_mills": 150,
        "labor_minutes": 10,
        "other_cents": 0,
        "freight_cents": 500,
        "shipping_cents": 300,
        "marketplace": "etsy",
        "fee_bps": 1000,
        "fixed_cents": 45,
        "reserve_bps": 0,
        "margin_bps": 3000,
    }
    for bad in ({"grams": -1}, {"watts": True}, {"margin_bps": 9000}, {"print_minutes": 0}, {"foo": 1}):
        assert (await async_client.put(url, json={"revision": 0, "inputs": {**inputs, **bad}})).status_code == 422
    data = {"revision": 0, "inputs": inputs}
    assert (await async_client.put(url, json={**data, "revision": None})).status_code == 422
    assert (await async_client.put(url, json={**data, "inputs": None})).status_code == 422
    assert (await async_client.put(url, json=data)).json() == {**data, "revision": 1}
    assert (await async_client.put(url, json=data)).status_code == 409
    data["revision"] = 1
    inputs["freight_cents"] = 600
    assert (await async_client.put(url, json=data)).status_code == 200
    assert (await async_client.put(url, json=data)).status_code == 409
    assert (await async_client.get(url)).json() == {**data, "revision": 2}
    await async_client.put(f"{BASE}/{product['id']}", json={**PRODUCT, "active": False})
    assert (await async_client.put(url, json={**data, "revision": 2})).status_code == 409
