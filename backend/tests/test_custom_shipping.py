"""Quote-only shipping integration. No real network or credentials."""

import json

import httpx
import pytest

from backend.app.core.auth import create_access_token
from backend.app.models.settings import Settings
from backend.app.models.user import User
from backend.app.services import business_shipping as shipping

BASE = "/api/v1/business/products/shipping"
PARCEL = {"length": 1200, "width": 800, "height": 400, "weight": 1650}
ADDRESS = {"street1": "1 Example St", "city": "Cleveland", "state": "OH", "zip": "44101"}
REQUEST = {"destination": ADDRESS, "parcel": PARCEL}
RATE = {"carrier": "USPS", "service": "Ground", "currency": "USD", "rate": "5.09", "mode": "test"}


@pytest.mark.asyncio
async def test_template_lifecycle(async_client):
    path = BASE + "/templates"
    data = {**PARCEL, "name": "Small"}
    assert (await async_client.post(path, json={**data, "weight": 0})).status_code == 422
    created = await async_client.post(path, json=data)
    assert created.status_code == 201
    assert (await async_client.post(path, json=data)).status_code == 409
    assert (await async_client.get(path)).json()["templates"] == [created.json()]
    assert (await async_client.delete(f"{path}/{created.json()['id']}")).status_code == 204
    assert (await async_client.get(path)).json()["templates"] == []
    assert (await async_client.post(BASE + "/quotes", json=REQUEST)).status_code == 403


@pytest.mark.asyncio
async def test_shipping_configuration_and_admin(async_client, db_session, monkeypatch):
    db_session.add_all([Settings(key="auth_enabled", value="true"), User(username="shipping-admin", role="admin")])
    await db_session.commit()
    path = BASE + "/quotes"
    headers = {"Authorization": "Bearer " + create_access_token({"sub": "shipping-admin"})}
    monkeypatch.delenv("EASYPOST_API_KEY", raising=False)
    assert (await async_client.post(path, json=REQUEST)).status_code == 401
    assert (await async_client.post(path, json=REQUEST, headers=headers)).status_code == 503
    monkeypatch.setenv("EASYPOST_API_KEY", "mock-key")
    monkeypatch.setenv("BAMBUDDY_SHIP_FROM", json.dumps(ADDRESS))
    settings = await async_client.get(BASE + "/templates", headers=headers)
    assert settings.json() == {"configured": True, "templates": []}

    async def unavailable(request, sender):
        raise shipping.QuoteUnavailable("private provider message")

    monkeypatch.setattr(shipping, "quote", unavailable)
    error = await async_client.post(path, json=REQUEST, headers=headers)
    assert error.status_code == 502
    assert "private" not in error.text


@pytest.mark.asyncio
async def test_rates_only(monkeypatch):
    monkeypatch.setenv("EASYPOST_API_KEY", "mock-key")
    calls = []

    async def post(self, url, **kwargs):
        calls.append(url)
        assert kwargs["auth"] == ("mock-key", "")
        shipment = kwargs["json"]["shipment"]
        assert shipment["parcel"] == {"length": "12.00", "width": "8.00", "height": "4.00", "weight": "16.50"}
        assert shipment["to_address"]["country"] == "US"
        return httpx.Response(200, json={"rates": [RATE, {**RATE, "rate": "3.5", "mode": "production"}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    req = shipping.QuoteRequest.model_validate(REQUEST)
    result = await shipping.quote(req, req.destination)
    assert calls == ["https://api.easypost.com/beta/rates"]
    assert [(r.cents, r.mode) for r in result] == [(350, "production"), (509, "test")]

    async def timeout(self, url, **kwargs):
        raise httpx.ReadTimeout("provider timeout")

    monkeypatch.setattr(httpx.AsyncClient, "post", timeout)
    with pytest.raises(shipping.QuoteUnavailable):
        await shipping.quote(req, req.destination)


def test_bad_rates_are_never_used():
    bad = [{"currency": "CAD"}, {"rate": "NaN"}, {"rate": "-5"}, {"mode": None}, {"rate": "1.111"}]
    assert shipping.parse_rates({"rates": [{**RATE, **case} for case in bad]}) == []
    with pytest.raises(shipping.QuoteUnavailable):
        shipping.parse_rates({"rates": None})
