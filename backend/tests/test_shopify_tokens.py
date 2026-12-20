"""Tests for Shopify expiring offline-token persistence and refresh."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

import httpx
from sqlalchemy.orm import Session

from app.models.merchant import Merchant
from app.models.store import ConnectedStore
from app.shopify.client import ShopifyGraphQLClient
from app.shopify.tokens import get_store_access_token
from app.utils.security import decrypt_token, encrypt_token


def test_refresh_rotates_and_encrypts_shopify_tokens(db: Session, monkeypatch) -> None:
    merchant = Merchant(
        email=f"token_refresh_{uuid.uuid4().hex[:8]}@example.com",
        password_hash="testhash",
        is_demo=False,
    )
    db.add(merchant)
    db.flush()

    now = datetime.now(timezone.utc)
    store = ConnectedStore(
        merchant_id=merchant.id,
        shop_domain="refresh-test.myshopify.com",
        access_token_encrypted=encrypt_token("old-access-token"),
        refresh_token_encrypted=encrypt_token("old-refresh-token"),
        access_token_expires_at=now - timedelta(minutes=1),
        refresh_token_expires_at=now + timedelta(days=30),
        is_active=True,
    )
    db.add(store)
    db.commit()

    def refresh(shop: str, refresh_token: str) -> dict[str, object]:
        assert shop == store.shop_domain
        assert refresh_token == "old-refresh-token"
        return {
            "access_token": "new-access-token",
            "refresh_token": "new-refresh-token",
            "expires_in": 3600,
            "refresh_token_expires_in": 7776000,
        }

    monkeypatch.setattr("app.shopify.tokens.refresh_offline_access_token", refresh)

    assert get_store_access_token(db, store) == "new-access-token"

    db.refresh(store)
    assert decrypt_token(store.access_token_encrypted) == "new-access-token"
    assert decrypt_token(store.refresh_token_encrypted) == "new-refresh-token"
    access_expiry = store.access_token_expires_at.replace(tzinfo=timezone.utc)
    refresh_expiry = store.refresh_token_expires_at.replace(tzinfo=timezone.utc)
    assert access_expiry > datetime.now(timezone.utc)
    assert refresh_expiry > access_expiry


def test_graphql_client_uses_current_token_provider(monkeypatch) -> None:
    sent_tokens: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent_tokens.append(request.headers["X-Shopify-Access-Token"])
        return httpx.Response(200, json={"data": {"shop": {"name": "Test"}}})

    original_client = httpx.Client
    monkeypatch.setattr(
        "app.shopify.client.httpx.Client",
        lambda timeout: original_client(transport=httpx.MockTransport(handler), timeout=timeout),
    )
    client = ShopifyGraphQLClient(
        "mock-store.myshopify.com",
        "initial-token",
        token_provider=lambda: "refreshed-token",
    )

    assert client.execute("query { shop { name } }") == {"shop": {"name": "Test"}}
    assert sent_tokens == ["refreshed-token"]
