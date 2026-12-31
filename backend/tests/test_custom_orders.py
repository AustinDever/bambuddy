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
