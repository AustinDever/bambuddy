import pytest

BASE = "/api/v1/business/products"
QR = "/api/v1/business/qr"
PRODUCT = {"sku": "QR-001", "name": "QR Holder", "description": "", "price_cents": 1200, "active": True}


@pytest.mark.asyncio
async def test_product_and_stock_qr_are_opaque_and_resolve(async_client):
    product = (await async_client.post(BASE, json=PRODUCT)).json()
    label = await async_client.get(f"{QR}/product/{product['id']}")
    assert label.status_code == 200, label.text
    data = label.json()
    assert data["kind"] == "product"
    assert data["target_id"] == product["id"]
    assert data["token"] in data["value"]
    assert product["name"] not in data["value"]
    assert "<svg" in data["svg"]
    assert (await async_client.get(f"{QR}/product/{product['id']}")).json()["token"] == data["token"]

    resolved = await async_client.get(f"{QR}/scan/{data['token']}")
    assert resolved.json() == {
        "kind": "product", "target_id": product["id"], "label": product["name"],
        "sku": product["sku"], "status": None, "balance": None,
    }

    movement = {"delta": 4, "expected_revision": 0, "reason": "Opening count"}
    assert (await async_client.post(f"{BASE}/{product['id']}/stock", json=movement)).status_code == 201
    stock = (await async_client.get(f"{QR}/stock/{product['id']}")).json()
    assert stock["label"] == f"{product['name']} inventory"
    assert (await async_client.post(f"{QR}/resolve", json={"token": stock["token"]})).json()["balance"] == 4


@pytest.mark.asyncio
async def test_order_qr_is_minimal_and_unknown_codes_fail(async_client):
    product = (await async_client.post(BASE, json=PRODUCT)).json()
    customer = (await async_client.post(f"{QR.replace('/qr', '/products/sales')}/customers", json={
        "name": "Private Customer", "contact": "private@example.test", "address": "1 Private St", "notes": "",
    })).json()
    order = (await async_client.post(f"{QR.replace('/qr', '/products/sales')}/orders", json={
        "customer_id": customer["id"], "channel": "Direct", "reference": "ORDER-REF",
        "items": [{"product_id": product["id"], "quantity": 1, "price": 1200, "cost": 500}],
        "shipping": 0, "freight": 0, "fees": 0, "packaging": 0,
    })).json()
    label = await async_client.get(f"{QR}/order/{order['id']}")
    assert label.status_code == 200
    assert (await async_client.get(f"{QR}/scan/{label.json()['token']}")).json() == {
        "kind": "order", "target_id": order["id"], "label": f"Order #{order['id']}",
        "sku": None, "status": "open", "balance": None,
    }
    assert (await async_client.get(f"{QR}/scan/not-a-real-token")).status_code == 404
    assert (await async_client.post(f"{QR}/resolve", json={"token": "short"})).status_code == 422
    assert (await async_client.get(f"{QR}/unknown/{product['id']}")).status_code == 422
