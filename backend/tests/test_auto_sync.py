"""Automatic sync scheduling and the sign-in attempt limit."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import sessionmaker

from app import auto_sync
from app.api.auth import login
from app.models.connection import DataSourceConnection
from app.schemas.auth import MerchantLogin
from tests.test_merchant_journey import _store_with_product, db  # noqa: F401 (fixture)


def test_only_stale_sources_sync_and_failures_wait(db, monkeypatch):
    store, _, _ = _store_with_product(db)
    store.access_token_encrypted = None
    now = datetime.now(timezone.utc)
    db.add_all([
        DataSourceConnection(store_id=store.id, provider="klaviyo", connection_status="connected"),
        DataSourceConnection(store_id=store.id, provider="judgeme", connection_status="connected",
                             last_sync_at=now - timedelta(hours=1)),
        DataSourceConnection(store_id=store.id, provider="ga4", connection_status="connected"),
    ])
    db.commit()
    synced = []

    def fail(self):
        synced.append(self.provider_name)
        raise RuntimeError("provider down")

    from app.integrations.connectors.store_apps.connectors import StoreAppConnector
    monkeypatch.setattr(StoreAppConnector, "incremental_sync", fail)
    auto_sync._attempted.clear()
    sessions = sessionmaker(bind=db.get_bind())

    auto_sync.run_due_syncs(sessions, 6)
    auto_sync.run_due_syncs(sessions, 6)

    # Fresh Judge.me and GA4 without a property are skipped; a failure is not retried at once.
    assert synced == ["klaviyo"]


def test_repeated_wrong_passwords_are_blocked(db):
    codes = []
    for _ in range(6):
        with pytest.raises(HTTPException) as error:
            login(MerchantLogin(email="nobody-limit@example.com", password="wrong-password"), db=db)
        codes.append(error.value.status_code)

    assert codes == [401] * 5 + [429]
