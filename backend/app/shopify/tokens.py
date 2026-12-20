"""Encrypted Shopify offline-token storage and refresh handling."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.store import ConnectedStore
from app.shopify.client import ShopifyApiError, ShopifyGraphQLClient
from app.shopify.oauth import refresh_offline_access_token
from app.utils.security import decrypt_token, encrypt_token

_REFRESH_EARLY_BY = timedelta(minutes=5)
_store_locks: dict[str, threading.Lock] = {}
_store_locks_guard = threading.Lock()


def _lock_for_store(store_id: str) -> threading.Lock:
    with _store_locks_guard:
        return _store_locks.setdefault(store_id, threading.Lock())


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _positive_seconds(token_data: dict[str, Any], field: str) -> int:
    try:
        seconds = int(token_data[field])
    except (KeyError, TypeError, ValueError) as exc:
        raise ShopifyApiError(
            f"Shopify token response did not include a valid {field}"
        ) from exc
    if seconds <= 0:
        raise ShopifyApiError(f"Shopify token response included an invalid {field}")
    return seconds


def get_store_access_token(db: Session, store: ConnectedStore) -> str:
    """Return a usable access token, rotating it before expiry when necessary."""
    if not store.access_token_encrypted:
        raise ShopifyApiError(
            f"Store {store.shop_domain} has no Shopify access token; reconnect it.",
            status_code=401,
        )

    if not store.refresh_token_encrypted or not store.access_token_expires_at:
        raise ShopifyApiError(
            f"Store {store.shop_domain} has a legacy non-expiring Shopify token. "
            "Reconnect the store to issue expiring offline tokens.",
            status_code=401,
        )

    now = datetime.now(timezone.utc)
    if _utc(store.access_token_expires_at) > now + _REFRESH_EARLY_BY:
        return decrypt_token(store.access_token_encrypted)

    with _lock_for_store(str(store.id)):
        locked_store = db.execute(
            select(ConnectedStore)
            .where(ConnectedStore.id == store.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one()

        if not locked_store.access_token_encrypted or not locked_store.refresh_token_encrypted:
            raise ShopifyApiError(
                f"Store {locked_store.shop_domain} has no refreshable Shopify token; reconnect it.",
                status_code=401,
            )

        now = datetime.now(timezone.utc)
        if (
            locked_store.access_token_expires_at
            and _utc(locked_store.access_token_expires_at) > now + _REFRESH_EARLY_BY
        ):
            return decrypt_token(locked_store.access_token_encrypted)

        if (
            locked_store.refresh_token_expires_at
            and _utc(locked_store.refresh_token_expires_at) <= now
        ):
            raise ShopifyApiError(
                f"Shopify refresh token expired for {locked_store.shop_domain}; reconnect the store.",
                status_code=401,
            )

        token_data = refresh_offline_access_token(
            locked_store.shop_domain,
            decrypt_token(locked_store.refresh_token_encrypted),
        )
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        if not access_token or not refresh_token:
            raise ShopifyApiError("Shopify refresh response did not include both rotated tokens")

        access_expires_in = _positive_seconds(token_data, "expires_in")
        refresh_expires_in = _positive_seconds(token_data, "refresh_token_expires_in")
        refreshed_at = datetime.now(timezone.utc)

        locked_store.access_token_encrypted = encrypt_token(access_token)
        locked_store.refresh_token_encrypted = encrypt_token(refresh_token)
        locked_store.access_token_expires_at = refreshed_at + timedelta(seconds=access_expires_in)
        locked_store.refresh_token_expires_at = refreshed_at + timedelta(seconds=refresh_expires_in)
        db.commit()
        return access_token


def create_store_graphql_client(db: Session, store: ConnectedStore) -> ShopifyGraphQLClient:
    """Build a GraphQL client that refreshes this store's token before requests."""
    access_token = get_store_access_token(db, store)
    return ShopifyGraphQLClient(
        shop_domain=store.shop_domain,
        access_token=access_token,
        token_provider=lambda: get_store_access_token(db, store),
    )
