"""Authorized Etsy and eBay order synchronization.

This module only reads documented marketplace APIs. It never scrapes pages,
creates labels, purchases postage, or silently creates Bambuddy sales. OAuth
tokens are encrypted with Bambuddy's existing at-rest secret helper and
external order IDs are unique per provider to make refreshes idempotent.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.auth import RequireAdminIfAuthEnabled
from backend.app.core.database import Base, get_db
from backend.app.core.encryption import mfa_decrypt, mfa_encrypt
from backend.app.core.config import settings as app_settings

_admin = RequireAdminIfAuthEnabled()
router = APIRouter(prefix="/marketplaces", tags=["custom-marketplaces"], dependencies=[_admin])
DB = Depends(get_db, scope="function")
PROVIDERS = {"etsy", "ebay"}
STATE_TTL = timedelta(minutes=10)


class MarketplaceConnection(Base):
    __tablename__ = "custom_marketplace_connections"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), unique=True)
    shop_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    access_token: Mapped[str] = mapped_column(String(4096))
    refresh_token: Mapped[str | None] = mapped_column(String(4096), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    last_sync: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class MarketplaceOrder(Base):
    __tablename__ = "custom_marketplace_orders"
    __table_args__ = (UniqueConstraint("provider", "external_id", name="uq_marketplace_order_external"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), index=True)
    external_id: Mapped[str] = mapped_column(String(180))
    status: Mapped[str] = mapped_column(String(40), default="open")
    imported: Mapped[bool] = mapped_column(default=False)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    payload: Mapped[dict] = mapped_column(JSON)


class OAuthState(Base):
    __tablename__ = "custom_marketplace_oauth_states"
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16))
    verifier: Mapped[str | None] = mapped_column(String(512), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    shop_id: str | None = Field(default=None, max_length=120)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _provider(provider: str) -> str:
    value = provider.casefold()
    if value not in PROVIDERS:
        raise HTTPException(404, "Provider must be etsy or ebay")
    return value


def _env(provider: str, suffix: str) -> str | None:
    return __import__("os").environ.get(f"BAMBUDDY_{provider.upper()}_{suffix}")


def _redirect() -> str:
    value = _env("marketplace", "REDIRECT_URI") or __import__("os").environ.get("BAMBUDDY_MARKETPLACE_REDIRECT_URI")
    if not value or not value.startswith("https://"):
        raise HTTPException(503, "Set BAMBUDDY_MARKETPLACE_REDIRECT_URI to an HTTPS callback URL")
    return value


def _status(row: MarketplaceConnection | None, provider: str) -> dict:
    return {
        "provider": provider,
        "configured": row is not None,
        "enabled": bool(row and row.enabled),
        "shop_id": row.shop_id if row else None,
        "last_sync": row.last_sync.isoformat() + "Z" if row and row.last_sync else None,
        "last_error": row.last_error if row else None,
    }


def _hash_state(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def _basic(client_id: str, secret: str) -> str:
    return "Basic " + base64.b64encode(f"{client_id}:{secret}".encode()).decode()


@router.get("")
async def connection_status(db: AsyncSession = DB):
    rows = {row.provider: row for row in await db.scalars(select(MarketplaceConnection))}
    return [_status(rows.get(provider), provider) for provider in sorted(PROVIDERS)]


@router.put("/{provider}", response_model=dict)
async def set_shop(provider: str, data: Setup, db: AsyncSession = DB):
    provider = _provider(provider)
    row = await db.scalar(select(MarketplaceConnection).where(MarketplaceConnection.provider == provider))
    if row is None:
        raise HTTPException(404, "Authorize this provider before setting its shop")
    row.shop_id = data.shop_id or None
    await db.commit()
    return _status(row, provider)


@router.post("/{provider}/authorize")
async def authorize(provider: str, db: AsyncSession = DB):
    provider = _provider(provider)
    client_id = _env(provider, "CLIENT_ID")
    if not client_id:
        raise HTTPException(503, f"BAMBUDDY_{provider.upper()}_CLIENT_ID is not configured")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    db.add(OAuthState(state_hash=_hash_state(state), provider=provider, verifier=mfa_encrypt(verifier),
                      expires_at=_now() + STATE_TTL))
    await db.commit()
    redirect = _redirect()
    if provider == "etsy":
        params = {
            "response_type": "code", "client_id": client_id, "redirect_uri": redirect,
            "scope": "transactions_r shops_r", "state": state,
            "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
        url = "https://www.etsy.com/oauth/connect?" + urlencode(params)
    else:
        params = {
            "client_id": client_id, "response_type": "code", "redirect_uri": redirect,
            "scope": "https://api.ebay.com/oauth/api_scope/sell.fulfillment.readonly",
            "state": state,
        }
        url = "https://auth.ebay.com/oauth2/authorize?" + urlencode(params)
    return {"provider": provider, "authorization_url": url, "expires_in": int(STATE_TTL.total_seconds())}


@router.get("/oauth/callback")
async def callback(
    code: str = Query(..., min_length=1, max_length=4096),
    state: str = Query(..., min_length=1, max_length=256),
    db: AsyncSession = DB,
):
    row = await db.scalar(select(OAuthState).where(OAuthState.state_hash == _hash_state(state)))
    if row is None or row.expires_at < _now():
        raise HTTPException(400, "OAuth state is invalid or expired")
    provider = row.provider
    verifier = mfa_decrypt(row.verifier or "")
    client_id = _env(provider, "CLIENT_ID")
    client_secret = _env(provider, "CLIENT_SECRET")
    if not client_id or not client_secret:
        raise HTTPException(503, "Provider OAuth credentials are not configured")
    redirect = _redirect()
    if provider == "etsy":
        token_url = "https://api.etsy.com/v3/public/oauth/token"
        data = {"grant_type": "authorization_code", "client_id": client_id, "redirect_uri": redirect,
                "code": code, "code_verifier": verifier}
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
    else:
        token_url = "https://api.sandbox.ebay.com/identity/v1/oauth2/token" if (_env(provider, "MODE") or "sandbox") == "sandbox" else "https://api.ebay.com/identity/v1/oauth2/token"
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect}
        headers = {"Authorization": _basic(client_id, client_secret), "Content-Type": "application/x-www-form-urlencoded"}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(token_url, data=data, headers=headers)
    if response.status_code >= 400:
        raise HTTPException(502, "Marketplace OAuth token exchange failed")
    token = response.json()
    access = token.get("access_token")
    if not access:
        raise HTTPException(502, "Marketplace OAuth response did not include an access token")
    connection = await db.scalar(select(MarketplaceConnection).where(MarketplaceConnection.provider == provider))
    if connection is None:
        connection = MarketplaceConnection(provider=provider, access_token=mfa_encrypt(access))
        db.add(connection)
    else:
        connection.access_token = mfa_encrypt(access)
    connection.refresh_token = mfa_encrypt(token["refresh_token"]) if token.get("refresh_token") else connection.refresh_token
    connection.expires_at = _now() + timedelta(seconds=int(token.get("expires_in", 3600)))
    await db.delete(row)
    await db.commit()
    return {"provider": provider, "connected": True, "message": "Authorization complete. Set shop_id when required, then run sync."}


async def _access(row: MarketplaceConnection, provider: str, db: AsyncSession) -> str:
    if row.expires_at and row.expires_at > _now() + timedelta(seconds=60):
        return mfa_decrypt(row.access_token)
    refresh = mfa_decrypt(row.refresh_token) if row.refresh_token else None
    client_id, secret = _env(provider, "CLIENT_ID"), _env(provider, "CLIENT_SECRET")
    if not refresh or not client_id or not secret:
        raise HTTPException(409, "Marketplace token expired; reconnect the provider")
    if provider == "etsy":
        url = "https://api.etsy.com/v3/public/oauth/token"
        data = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh}
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
    else:
        url = "https://api.sandbox.ebay.com/identity/v1/oauth2/token" if (_env(provider, "MODE") or "sandbox") == "sandbox" else "https://api.ebay.com/identity/v1/oauth2/token"
        data = {"grant_type": "refresh_token", "refresh_token": refresh}
        headers = {"Authorization": _basic(client_id, secret), "Content-Type": "application/x-www-form-urlencoded"}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(url, data=data, headers=headers)
    if response.status_code >= 400:
        raise HTTPException(502, "Marketplace token refresh failed")
    token = response.json()
    row.access_token = mfa_encrypt(token["access_token"])
    if token.get("refresh_token"):
        row.refresh_token = mfa_encrypt(token["refresh_token"])
    row.expires_at = _now() + timedelta(seconds=int(token.get("expires_in", 3600)))
    await db.commit()
    return token["access_token"]


def _etsy_order(item: dict) -> tuple[str, str, dict]:
    external = str(item.get("receipt_id") or item.get("receiptId") or "")
    status = str(item.get("status") or item.get("order_status") or "open")
    return external, status, item


def _ebay_order(item: dict) -> tuple[str, str, dict]:
    external = str(item.get("orderId") or "")
    status = str(item.get("orderFulfillmentStatus") or item.get("orderPaymentStatus") or "open")
    return external, status, item


@router.post("/{provider}/sync")
async def sync(provider: str, db: AsyncSession = DB):
    provider = _provider(provider)
    row = await db.scalar(select(MarketplaceConnection).where(MarketplaceConnection.provider == provider))
    if row is None or not row.enabled:
        raise HTTPException(409, "Authorize the provider before syncing")
    if provider == "etsy" and not row.shop_id:
        raise HTTPException(409, "Set the Etsy shop_id before syncing")
    access = await _access(row, provider, db)
    if provider == "etsy":
        url = f"https://openapi.etsy.com/v3/application/shops/{row.shop_id}/receipts"
        headers = {"x-api-key": _env(provider, "CLIENT_ID") or "", "Authorization": f"Bearer {access}"}
        params = {"limit": 100, "was_paid": "true", "was_shipped": "false"}
    else:
        host = "api.sandbox.ebay.com" if (_env(provider, "MODE") or "sandbox") == "sandbox" else "api.ebay.com"
        url = f"https://{host}/sell/fulfillment/v1/order"
        headers = {"Authorization": f"Bearer {access}", "Accept": "application/json"}
        params = {"limit": 100, "fieldGroups": "TAX"}
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(url, headers=headers, params=params)
    if response.status_code in (401, 403):
        row.last_error = "Provider denied access. Verify OAuth scopes and shop/account permissions."
        await db.commit()
        raise HTTPException(502, row.last_error)
    if response.status_code >= 400:
        row.last_error = f"Provider returned HTTP {response.status_code}"
        await db.commit()
        raise HTTPException(502, "Marketplace order sync failed")
    payload = response.json()
    items = payload.get("results", payload.get("receipts", []))
    seen = 0
    for item in items[:100]:
        external, status, normalized = _etsy_order(item) if provider == "etsy" else _ebay_order(item)
        if not external:
            continue
        existing = await db.scalar(select(MarketplaceOrder).where(MarketplaceOrder.provider == provider, MarketplaceOrder.external_id == external))
        if existing is None:
            db.add(MarketplaceOrder(provider=provider, external_id=external, status=status, payload=normalized))
            seen += 1
        else:
            existing.status, existing.payload = status, normalized
    row.last_sync, row.last_error = _now(), None
    await db.commit()
    return {"provider": provider, "received": len(items), "new": seen, "checked_at": row.last_sync.isoformat() + "Z"}


@router.get("/orders")
async def orders(provider: str | None = Query(default=None), db: AsyncSession = DB):
    query = select(MarketplaceOrder).order_by(MarketplaceOrder.received_at.desc()).limit(200)
    if provider:
        query = query.where(MarketplaceOrder.provider == _provider(provider))
    return [{"id": x.id, "provider": x.provider, "external_id": x.external_id, "status": x.status,
             "imported": x.imported, "received_at": x.received_at.isoformat() + "Z", "payload": x.payload} for x in await db.scalars(query)]


@router.post("/orders/{order_id}/acknowledge")
async def acknowledge(order_id: int, db: AsyncSession = DB):
    row = await db.get(MarketplaceOrder, order_id)
    if row is None:
        raise HTTPException(404, "Marketplace order not found")
    row.imported = True
    await db.commit()
    return {"id": row.id, "acknowledged": True}
