import pytest

from backend.app.core.auth import create_access_token
from backend.app.models.settings import Settings
from backend.app.models.user import User

BASE = "/api/v1/business/products"
SALES = BASE + "/sales"


async def setup_sale(client):
    customer = (await client.post(SALES + "/customers", json={"name": "Shop"})).json()
    items = []
    for sku in ["A", "B"]:
        pid = (await client.post(BASE, json={"sku": sku, "name": sku})).json()["id"]
        items.append({"product_id": pid, "price": 1200, "cost": 300, "quantity": 2})
    payload = dict(customer_id=customer["id"], items=items, channel="Etsy", fees=100, freight=500,
                   packaging=50, shipping=200)
    result = await client.post(SALES + "/orders", json=payload)
    assert result.status_code == 201, result.text
    return result.json()


@pytest.mark.asyncio
async def test_order_allocations(async_client):
    client = async_client
    order = await setup_sale(client)
    assert order["profit"] == 3150
    url = f"{SALES}/orders/{order['id']}"
    stock = f"{BASE}/{order['items'][0]['product_id']}/stock"
    movement = {"delta": 1, "reason": "Built", "expected_revision": 0}
    assert (await client.post(stock, json=movement)).status_code == 201
    request = {"action": "allocate", "revision": 1}
    response = await client.post(url, json=request)
    assert response.status_code == 200, response.text
    partial = response.json()
    assert partial["status"] == "production"
    assert [i["allocated"] for i in partial["items"]] == [1, 0]
    assert (await client.post(url, json=request)).status_code == 409
    assert (await client.post(url, json={"action": "ship", "revision": 2})).status_code == 409
    assert (await client.get(stock)).json()["balance"] == 0
    cancel = {"action": "cancel", "revision": 2}
    assert (await client.post(url, json=cancel)).json()["status"] == "cancelled"
    assert (await client.post(url, json=cancel)).status_code == 409
    assert (await client.get(stock)).json()["balance"] == 1


@pytest.mark.asyncio
async def test_order_stock_audit_requires_admin(async_client, db_session):
    order = await setup_sale(async_client)
    url = f"{SALES}/orders/{order['id']}"
    stock = f"{BASE}/{order['items'][0]['product_id']}/stock"
    movement = {"delta": 1, "reason": "Built", "expected_revision": 0}
    assert (await async_client.post(stock, json=movement)).status_code == 201

    admin = User(username="order-admin", role="admin")
    db_session.add_all([Settings(key="auth_enabled", value="true"), admin, User(username="reader", role="user")])
    await db_session.commit()
    await db_session.refresh(admin)
    actor_id = admin.id
    request = {"action": "allocate", "revision": 1}
    assert (await async_client.post(url, json=request)).status_code == 401
    token = create_access_token({"sub": "reader"})
    denied = await async_client.post(url, json=request, headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 403

    token = create_access_token({"sub": "order-admin"})
    headers = {"Authorization": f"Bearer {token}"}
    assert (await async_client.post(url, json=request, headers=headers)).status_code == 200
    cancel = {"action": "cancel", "revision": 2}
    assert (await async_client.post(url, json=cancel, headers=headers)).status_code == 200
    ledger = (await async_client.get(stock, headers=headers)).json()
    assert [entry["actor_id"] for entry in ledger["movements"]] == [actor_id, actor_id, None]


async def ready_order(client):
    order = await setup_sale(client)
    url = f"{SALES}/orders/{order['id']}"
    for item in order["items"]:
        stock = f"{BASE}/{item['product_id']}/stock"
        movement = {"delta": 2, "reason": "Built", "expected_revision": 0}
        assert (await client.post(stock, json=movement)).status_code == 201
    response = await client.post(url, json={"action": "allocate", "revision": 1})
    assert response.json()["status"] == "ready"
    return url


@pytest.mark.asyncio
async def test_external_fulfillment(async_client):
    import base64

    client = async_client
    url = await ready_order(client)
    pdf = b"%PDF-1.4\n%%EOF"
    data = dict(revision=2, source="Etsy", carrier="USPS", tracking="T1", status="Label created", actual=601)
    assert (await client.put(url + "/shipment", json={**data, "pdf": "abc"})).status_code == 422
    assert (await client.put(url + "/shipment", json={**data, "actual": None})).status_code == 422
    data["pdf"] = base64.b64encode(pdf).decode()
    response = await client.put(url + "/shipment", json=data)
    assert response.status_code == 200, response.text
    assert response.json()["adjusted_profit"] == 3049
    assert response.json()["profit"] == 3150
    assert (await client.get(url + "/label")).content == pdf
    assert (await client.put(url + "/shipment", json=data)).status_code == 409
    assert (await client.post(url, json={"action": "cancel", "revision": 3})).status_code == 409
    assert (await client.post(url, json={"action": "ship", "revision": 3})).json()["status"] == "shipped"


@pytest.mark.asyncio
async def test_uncertain_purchase(async_client, db_session, monkeypatch):
    from unittest.mock import AsyncMock

    from backend.app.services import business_labels as labels

    url = await ready_order(async_client)
    db_session.add_all([Settings(key="auth_enabled", value="true"), User(username="shipper", role="admin")])
    await db_session.commit()
    headers = {"Authorization": "Bearer " + create_access_token({"sub": "shipper"})}

    async def post(path, data):
        return await async_client.post(url + path, json=data, headers=headers)

    monkeypatch.setenv("BAMBUDDY_BUY_POSTAGE", "1")
    monkeypatch.setattr(labels, "configured", lambda: True)
    rate = dict(mode="production", id="rate_1", cents=612)
    offer = dict(mode="production", rates=[rate], sid="shp_1", destination={}, parcel={})
    monkeypatch.setattr(labels, "prepare", AsyncMock(return_value=offer))
    buy = AsyncMock(side_effect=labels.Unavailable)
    monkeypatch.setattr(labels, "buy", buy)
    request = dict(revision=2, destination=dict(name="Test", street1="1 Test", city="Cleveland", state="OH",
                                               zip="44101"), parcel=dict(length=500, width=300, height=200, weight=400))
    assert (await post("/rates", request)).status_code == 200
    purchase = dict(revision=3, confirmed_cents=612, rate_id="rate_1", confirmation="BUY POSTAGE")
    assert (await post("/buy", {**purchase, "confirmed_cents": 611})).status_code == 409
    assert (await post("/buy", purchase)).status_code == 502
    assert (await post("/buy", purchase)).status_code == 409
    assert (await post("", dict(revision=4, action="ship"))).status_code == 409
    monkeypatch.setattr(labels, "refresh", AsyncMock(return_value=dict(source="EasyPost", actual=612)))
    assert (await post("/refresh", dict(revision=4))).json()["adjusted_profit"] == 3038
    buy.assert_awaited_once()
