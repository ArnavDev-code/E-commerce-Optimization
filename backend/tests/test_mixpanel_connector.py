"""Tests for the Mixpanel connector: client parsing, connect flow, sync, and engine wiring."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.mixpanel import (
    connect_mixpanel,
    disconnect_mixpanel,
    get_mixpanel_status,
    trigger_mixpanel_sync,
)
from app.engine.analytics_engine import AnalyticsEngine
from app.integrations.connectors.mixpanel.client import (
    MixpanelAuthError,
    MixpanelClient,
    MixpanelClientError,
    MixpanelRateLimitError,
    base_url_for_region,
    validate_project_id,
)
from app.integrations.connectors.mixpanel.connector import MixpanelConnector
from app.integrations.connectors.mixpanel.normalizer import match_events_to_stages
from app.integrations.connectors.mixpanel.schemas import MixpanelConnectRequest, MixpanelSyncRequest
from app.integrations.registry import ConnectorRegistry
from app.models.analytics import ExternalAnalyticsMetric
from app.models.connection import DataSourceConnection
from app.models.merchant import Merchant
from app.models.store import ConnectedStore
from app.utils.security import decrypt_token, hash_password

TODAY = datetime.now(timezone.utc).date()
DAY1, DAY2 = TODAY - timedelta(days=2), TODAY - timedelta(days=1)

EVENTS = ["Product Viewed", "Product Added", "Checkout Started", "Some Custom Event"]
OVERALL = {
    "Product Viewed": {DAY1: 100, DAY2: 120},
    "Product Added": {DAY1: 20, DAY2: 30},
    "Checkout Started": {DAY1: 8, DAY2: 9},
}
BY_SOURCE = {
    "Product Viewed": {"google": {DAY1: 60, DAY2: 70}, "undefined": {DAY1: 40, DAY2: 50}},
    "Product Added": {"google": {DAY1: 15, DAY2: 20}, "undefined": {DAY1: 5, DAY2: 10}},
    "Checkout Started": {"google": {DAY1: 5, DAY2: 6}, "undefined": {DAY1: 3, DAY2: 3}},
}


def _store(db: Session, email: str = "mp@test.com", domain: str = "mp.myshopify.com") -> ConnectedStore:
    merchant = Merchant(email=email, password_hash=hash_password("TestPass123!"), name="MP", is_demo=False)
    db.add(merchant)
    db.flush()
    store = ConnectedStore(
        merchant_id=merchant.id, platform="shopify", shop_domain=domain, is_active=True, data_source="shopify"
    )
    db.add(store)
    db.commit()
    return store


def _payload(**over) -> MixpanelConnectRequest:
    base = dict(
        service_account_username="svc.abc123.mp-service-account",
        service_account_secret="s3cret-value-123",
        project_id="3456789",
        region="us",
    )
    base.update(over)
    return MixpanelConnectRequest(**base)


def _fake_daily_counts(self, event, start, end, segment_property=None, segment_limit=25):
    if segment_property:
        return BY_SOURCE[event]
    return {event: OVERALL[event]}


def _connect(db: Session, store: ConnectedStore) -> None:
    with patch.object(MixpanelClient, "test_connection", return_value=True):
        connect_mixpanel(_payload(), store, db)


def test_registered_and_input_validation() -> None:
    assert "mixpanel" in ConnectorRegistry.list_providers()
    assert base_url_for_region("EU") == "https://eu.mixpanel.com"
    with pytest.raises(MixpanelClientError):
        base_url_for_region("http://169.254.169.254")  # free text is never accepted as a host
    with pytest.raises(MixpanelClientError):
        validate_project_id("12; DROP")
    assert validate_project_id(" 42 ") == "42"


def test_client_parses_segmentation_and_event_names() -> None:
    client = MixpanelClient("user", "secret-123", "99")
    seg = {"data": {"series": ["2026-01-01"], "values": {"Product Viewed": {"2026-01-01": 5, "bad": "x"}}}}
    with patch.object(MixpanelClient, "_get", return_value=seg) as get:
        out = client.daily_counts("Product Viewed", date(2026, 1, 1), date(2026, 1, 1), segment_property="utm_source")
    assert out == {"Product Viewed": {date(2026, 1, 1): 5}}
    sent = get.call_args.args[1]
    assert sent["on"] == 'properties["utm_source"]' and sent["unit"] == "day"
    with patch.object(MixpanelClient, "_get", return_value={"nope": 1}):
        with pytest.raises(MixpanelClientError):
            client.daily_counts("x", date(2026, 1, 1), date(2026, 1, 2))
    with patch.object(MixpanelClient, "_get", return_value={"error": "x"}):
        with pytest.raises(MixpanelClientError):
            client.event_names()


def test_event_matching_uses_defaults_and_custom_mapping() -> None:
    matched = match_events_to_stages(
        ["Product Viewed", "view_item", "Added Item", "Order Completed", "Other"],
        {"add_to_carts": "Added Item"},
    )
    assert matched["product_views"] == ["Product Viewed", "view_item"]
    assert matched["add_to_carts"] == ["Added Item"]
    assert matched["purchases"] == ["Order Completed"]
    assert "checkouts" not in matched


def test_connect_encrypts_secret_and_hides_it(db: Session) -> None:
    store = _store(db)
    with patch.object(MixpanelClient, "test_connection", return_value=True):
        res = connect_mixpanel(_payload(project_name="Main shop", region="eu"), store, db)
    assert res.is_connected and res.provider_property_id == "3456789" and res.region == "eu"
    assert res.provider_property_name == "Main shop"
    assert "s3cret" not in res.model_dump_json()

    conn = db.execute(select(DataSourceConnection).where(DataSourceConnection.provider == "mixpanel")).scalar_one()
    assert conn.encrypted_access_token != "s3cret-value-123"
    assert decrypt_token(conn.encrypted_access_token) == "s3cret-value-123"
    assert conn.provider_endpoint == "https://eu.mixpanel.com"
    assert get_mixpanel_status(store, db).service_account_username == "svc.abc123.mp-service-account"


def test_connect_rejects_bad_credentials_and_bad_input(db: Session) -> None:
    store = _store(db)
    with patch.object(MixpanelClient, "test_connection", side_effect=MixpanelAuthError("Invalid secret")):
        with pytest.raises(HTTPException) as exc:
            connect_mixpanel(_payload(), store, db)
    # Not 401: the web app reads that as its own session expiring and signs the merchant out.
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        connect_mixpanel(_payload(project_id="abc"), store, db)
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        connect_mixpanel(_payload(region="https://evil.example"), store, db)
    assert exc.value.status_code == 400
    assert db.execute(select(DataSourceConnection)).first() is None


def test_sync_stores_daily_rows_and_leaves_untracked_stages_unavailable(db: Session) -> None:
    store = _store(db)
    _connect(db, store)
    with patch.object(MixpanelClient, "event_names", return_value=EVENTS), \
         patch.object(MixpanelClient, "daily_counts", _fake_daily_counts):
        res = trigger_mixpanel_sync(store, db, MixpanelSyncRequest(days=7))
    assert res.success and "product views" in res.message

    rows = db.execute(select(ExternalAnalyticsMetric).where(ExternalAnalyticsMetric.provider == "mixpanel")).scalars().all()
    overall = {r.report_date: r for r in rows if r.dimension_type == "overall"}
    assert len(overall) == 7
    assert overall[DAY1].product_views == 100 and overall[DAY1].add_to_carts == 20 and overall[DAY1].checkouts == 8
    assert overall[DAY1].purchases is None and overall[DAY1].page_views is None  # untracked, not zero
    assert overall[DAY1].sessions is None
    assert overall[TODAY].product_views == 0  # tracked event, no activity that day

    sources = {(r.dimension_value, r.report_date): r for r in rows if r.dimension_type == "source"}
    assert sources[("google", DAY2)].product_views == 70
    assert sources[("direct", DAY1)].add_to_carts == 5  # "undefined" -> direct

    # Re-syncing replaces the window instead of duplicating it.
    with patch.object(MixpanelClient, "event_names", return_value=EVENTS), \
         patch.object(MixpanelClient, "daily_counts", _fake_daily_counts):
        trigger_mixpanel_sync(store, db, MixpanelSyncRequest(days=7))
    assert len(db.execute(select(ExternalAnalyticsMetric)).scalars().all()) == len(rows)

    assert get_mixpanel_status(store, db).tracked_stages == ["add_to_carts", "checkouts", "product_views"]


def test_engine_uses_mixpanel_funnel_and_dashboard_health(db: Session) -> None:
    store = _store(db)
    _connect(db, store)
    with patch.object(MixpanelClient, "event_names", return_value=EVENTS), \
         patch.object(MixpanelClient, "daily_counts", _fake_daily_counts):
        trigger_mixpanel_sync(store, db, MixpanelSyncRequest(days=7))

    engine = AnalyticsEngine(db, store.id)
    funnel = engine.compute_funnel_breakdown(TODAY - timedelta(days=6), TODAY)
    assert funnel.data_source == "mixpanel"
    stages = {s.stage: s for s in funnel.stages}
    assert stages["Product Views"].count == 220 and stages["Add to Cart"].count == 50
    assert stages["Checkout Started"].count == 17
    assert {s.segment_value for s in funnel.source_breakdown} == {"google", "direct"}
    assert "mixpanel" in funnel.data_coverage.available_sources

    explicit = engine.compute_funnel_breakdown(TODAY - timedelta(days=6), TODAY, data_source="mixpanel")
    assert explicit.data_source == "mixpanel"
    kpis = engine.compute_overview_kpis(TODAY - timedelta(days=6), TODAY)
    assert kpis.data_source == "mixpanel"


def test_sync_failures_are_reported_and_recorded(db: Session) -> None:
    store = _store(db)
    _connect(db, store)
    with patch.object(MixpanelClient, "event_names", side_effect=MixpanelRateLimitError("slow down")):
        res = trigger_mixpanel_sync(store, db, MixpanelSyncRequest(days=7))
    assert not res.success and "slow down" in (res.error or "")
    conn = MixpanelConnector(db, store.id).get_connection()
    assert conn.connection_status == "connected" and conn.last_sync_error == "slow down"

    with patch.object(MixpanelClient, "event_names", side_effect=MixpanelAuthError("revoked")):
        res = trigger_mixpanel_sync(store, db, MixpanelSyncRequest(days=7))
    assert not res.success
    assert MixpanelConnector(db, store.id).get_connection().connection_status == "error"


def test_sync_requires_connection_and_valid_range(db: Session) -> None:
    store = _store(db)
    with pytest.raises(HTTPException) as exc:
        trigger_mixpanel_sync(store, db, None)
    assert exc.value.status_code == 400
    _connect(db, store)
    with pytest.raises(HTTPException) as exc:
        trigger_mixpanel_sync(store, db, MixpanelSyncRequest(start_date=TODAY - timedelta(days=200), end_date=TODAY))
    assert exc.value.status_code == 422


def test_disconnect_clears_credentials(db: Session) -> None:
    store = _store(db)
    _connect(db, store)
    disconnect_mixpanel(store, db)
    conn = MixpanelConnector(db, store.id).get_connection()
    assert conn.encrypted_access_token is None and conn.connection_status == "disconnected"
    assert not get_mixpanel_status(store, db).is_connected
