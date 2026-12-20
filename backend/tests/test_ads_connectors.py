from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.google_ads import (
    google_ads_oauth_callback,
    list_google_ads_accounts,
    select_google_ads_account,
    sync_google_ads_data,
)
from app.api.meta_ads import (
    meta_ads_oauth_callback,
    select_meta_ads_account,
    sync_meta_ads_data,
)
from app.demo.seed_data import seed_demo_data
from app.engine.analytics_engine import AnalyticsEngine
from app.integrations.connectors.google_ads.connector import GoogleAdsConnector
from app.integrations.base import SyncResult
from app.integrations.connectors.google_ads.normalizer import normalize_google_ads_rows
from app.integrations.connectors.google_ads.schemas import (
    GoogleAdsSelectAccountRequest,
    GoogleAdsSyncRequest,
)
from app.integrations.connectors.google_ads.client import GoogleAdsClient
from app.integrations.connectors.meta_ads.connector import MetaAdsConnector
from app.integrations.connectors.meta_ads.client import MetaAdsClient
from app.integrations.connectors.meta_ads.normalizer import normalize_meta_insights
from app.integrations.connectors.meta_ads.schemas import (
    MetaSelectAccountRequest,
    MetaSyncRequest,
)
from app.models.ads import AdPerformanceMetric
from app.models.connection import DataSourceConnection
from app.models.store import ConnectedStore
from app.utils.security import (
    decrypt_token,
    encrypt_token,
    generate_provider_oauth_state,
    verify_provider_oauth_state,
)


def _connected_store(db: Session, provider: str) -> ConnectedStore:
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None
    db.add(
        DataSourceConnection(
            store_id=store.id,
            provider=provider,
            auth_type="oauth",
            encrypted_access_token="encrypted-token",
            connection_status="connected",
        )
    )
    db.commit()
    return store


def test_google_account_selection_uses_only_discovered_account_metadata(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _connected_store(db, "google_ads")
    monkeypatch.setattr(
        GoogleAdsConnector,
        "discover_resources",
        lambda self: [
            {
                "customer_id": "1234567890",
                "descriptive_name": "Verified customer",
                "currency_code": "CAD",
                "time_zone": "America/Toronto",
                "is_manager": False,
                "login_customer_id": "9999999999",
            }
        ],
    )

    response = select_google_ads_account(
        payload=GoogleAdsSelectAccountRequest(
            customer_id="123-456-7890",
            descriptive_name="Untrusted name",
            currency_code="EUR",
            time_zone="Europe/Paris",
            login_customer_id="1111111111",
        ),
        store=store,
        db=db,
    )

    connection = db.query(DataSourceConnection).filter_by(provider="google_ads").one()
    assert response.provider_property_name == "Verified customer"
    assert connection.config_json == {
        "login_customer_id": "9999999999",
        "currency_code": "CAD",
        "time_zone": "America/Toronto",
    }


def test_google_account_selection_rejects_undiscovered_account(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _connected_store(db, "google_ads")
    monkeypatch.setattr(GoogleAdsConnector, "discover_resources", lambda self: [])

    with pytest.raises(HTTPException) as exc_info:
        select_google_ads_account(
            payload=GoogleAdsSelectAccountRequest(
                customer_id="1234567890",
                descriptive_name="Untrusted",
            ),
            store=store,
            db=db,
        )

    assert exc_info.value.status_code == 403


def test_google_ads_account_route_surfaces_partial_discovery_errors(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _connected_store(db, "google_ads")
    warning = (
        "Customer 1234567890 skipped: USER_PERMISSION_DENIED - "
        "The user does not have access to this customer."
    )
    fake_client = SimpleNamespace(
        discover_accounts=lambda: [
            {
                "customer_id": "6829204444",
                "descriptive_name": "Available account",
                "currency_code": "USD",
            }
        ],
        discovery_errors=[warning],
    )
    monkeypatch.setattr(
        GoogleAdsConnector,
        "_get_client",
        lambda self: fake_client,
    )

    response = list_google_ads_accounts(store=store, db=db)

    assert response.total_accounts == 1
    assert response.accounts[0].customer_id == "6829204444"
    assert response.warnings == [warning]


def test_meta_account_selection_rejects_undiscovered_account(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _connected_store(db, "meta_ads")
    monkeypatch.setattr(MetaAdsConnector, "discover_resources", lambda self: [])

    with pytest.raises(HTTPException) as exc_info:
        select_meta_ads_account(
            payload=MetaSelectAccountRequest(
                ad_account_id="act_123",
                name="Untrusted",
            ),
            store=store,
            db=db,
        )

    assert exc_info.value.status_code == 403


def test_provider_oauth_state_is_bound_to_provider_and_store(db: Session) -> None:
    store = _connected_store(db, "google_ads")
    state = generate_provider_oauth_state(store.id, "google_ads_oauth")

    assert verify_provider_oauth_state(state, "google_ads_oauth") == store.id
    with pytest.raises(ValueError):
        verify_provider_oauth_state(state, "meta_ads_oauth")


def test_google_ads_oauth_callback_persists_encrypted_tokens(db: Session) -> None:
    store = _connected_store(db, "google_ads")
    state = generate_provider_oauth_state(store.id, "google_ads_oauth")
    with patch(
        "app.api.google_ads.exchange_code_for_tokens",
        return_value={
            "access_token": "google-access",
            "refresh_token": "google-refresh",
            "expires_in": 3600,
            "scope": "https://www.googleapis.com/auth/adwords",
        },
    ), patch.object(GoogleAdsConnector, "test_connection", return_value=True):
        response = google_ads_oauth_callback(code="oauth-code", state=state, db=db)

    connection = db.query(DataSourceConnection).filter_by(provider="google_ads").one()
    assert "status=google_ads_connected" in response.headers["location"]
    assert decrypt_token(connection.encrypted_access_token) == "google-access"
    assert decrypt_token(connection.encrypted_refresh_token) == "google-refresh"


def test_meta_ads_oauth_callback_persists_encrypted_token(db: Session) -> None:
    store = _connected_store(db, "meta_ads")
    state = generate_provider_oauth_state(store.id, "meta_ads_oauth")
    with patch(
        "app.api.meta_ads.exchange_code_for_token",
        return_value={"access_token": "meta-access", "expires_in": 3600},
    ), patch.object(MetaAdsConnector, "test_connection", return_value=True):
        response = meta_ads_oauth_callback(code="oauth-code", state=state, db=db)

    connection = db.query(DataSourceConnection).filter_by(provider="meta_ads").one()
    assert "status=meta_ads_connected" in response.headers["location"]
    assert decrypt_token(connection.encrypted_access_token) == "meta-access"


def test_google_ads_gaql_search_follows_page_tokens() -> None:
    client = GoogleAdsClient(access_token="test-token")
    responses = [
        {"results": [{"id": 1}], "nextPageToken": "next-page"},
        {"results": [{"id": 2}]},
    ]
    with patch.object(client, "_request", side_effect=responses) as request:
        rows = client.search_gaql("123-456-7890", "SELECT customer.id FROM customer")

    assert rows == [{"id": 1}, {"id": 2}]
    assert request.call_args_list[0].kwargs["json_body"] == {
        "query": "SELECT customer.id FROM customer"
    }
    assert request.call_args_list[1].kwargs["json_body"]["pageToken"] == "next-page"
    assert all(
        "pageSize" not in call.kwargs["json_body"]
        for call in request.call_args_list
    )


@pytest.mark.parametrize(
    ("route", "request_model", "connector_path"),
    [
        (
            sync_google_ads_data,
            GoogleAdsSyncRequest,
            "app.api.google_ads.GoogleAdsConnector",
        ),
        (
            sync_meta_ads_data,
            MetaSyncRequest,
            "app.api.meta_ads.MetaAdsConnector",
        ),
    ],
)
def test_ads_sync_routes_forward_historical_date_range(
    route,
    request_model,
    connector_path: str,
) -> None:
    start_date = date(2025, 1, 1)
    end_date = date(2025, 1, 14)
    connector = SimpleNamespace(
        initial_sync=MagicMock(
            return_value=SyncResult(success=True, records_synced=2)
        )
    )
    with patch(connector_path, return_value=connector):
        response = route(
            store=SimpleNamespace(id=uuid.uuid4()),
            db=None,
            payload=request_model(start_date=start_date, end_date=end_date),
        )

    assert response.success is True
    connector.initial_sync.assert_called_once_with(date_range=(start_date, end_date))


def test_google_ads_normalizer_preserves_ad_group_dimensions() -> None:
    rows = [
        {
            "customer": {"currencyCode": "USD", "timeZone": "America/Los_Angeles"},
            "campaign": {"id": "10", "name": "Campaign", "status": "ENABLED"},
            "adGroup": {"id": "20", "name": "Brand group", "status": "ENABLED"},
            "segments": {"date": "2026-12-01"},
            "metrics": {"impressions": "100", "clicks": "5", "costMicros": "1250000"},
        },
        {
            "customer": {"currencyCode": "USD"},
            "campaign": {"id": "10", "name": "Campaign"},
            "ad_group": {"id": "21", "name": "Generic group"},
            "segments": {"date": "2026-12-01"},
            "metrics": {"impressions": "50", "clicks": "2", "cost_micros": "500000"},
        },
    ]

    metrics = normalize_google_ads_rows(
        rows=rows,
        store_id=uuid.uuid4(),
        connection_id=None,
        ad_account_id="1234567890",
    )

    assert {metric.ad_set_id for metric in metrics} == {"20", "21"}
    assert {metric.ad_set_name for metric in metrics} == {"Brand group", "Generic group"}
    assert sum(metric.impressions or 0 for metric in metrics) == 150
    assert sum(metric.spend or Decimal("0") for metric in metrics) == Decimal("1.75")


def test_meta_insights_client_requests_campaign_and_ad_levels_with_pagination() -> None:
    client = MetaAdsClient(access_token="test-token")
    responses = [
        {
            "data": [{"campaign_id": "1", "ad_id": "a"}],
            "paging": {"next": "https://graph.facebook.com/v27.0/next"},
        },
        {"data": [{"campaign_id": "1", "ad_id": "b"}], "paging": {}},
    ]
    with patch.object(client, "_request", side_effect=responses) as request:
        rows = client.fetch_campaign_insights(
            "act_123",
            date(2026, 12, 1),
            date(2026, 12, 2),
            level="ad",
        )

    assert [row["ad_id"] for row in rows] == ["a", "b"]
    first_params = request.call_args_list[0].kwargs["params"]
    assert first_params["level"] == "ad"
    assert "adset_id,adset_name,ad_id" in first_params["fields"]


def test_meta_sync_persists_campaign_and_ad_level_rows(db: Session, monkeypatch) -> None:
    store = _connected_store(db, "meta_ads")
    connection = db.query(DataSourceConnection).filter_by(provider="meta_ads").one()
    connection.encrypted_access_token = encrypt_token("meta-access-token")
    connection.provider_property_id = "act_123"
    connection.connection_status = "connected"
    db.commit()
    levels = []

    class FakeMetaClient:
        def fetch_campaign_insights(self, ad_account_id, start_date, end_date, level):
            levels.append(level)
            row = {
                "campaign_id": "campaign-1",
                "campaign_name": "Campaign",
                "date_start": "2026-12-01",
                "impressions": "100",
                "clicks": "5",
                "spend": "10.00",
            }
            if level == "ad":
                row.update({"adset_id": "adset-1", "adset_name": "Ad set", "ad_id": "ad-1"})
            return [row]

    monkeypatch.setattr(MetaAdsConnector, "_get_client", lambda self: FakeMetaClient())
    result = MetaAdsConnector(db=db, store_id=store.id).initial_sync(
        date_range=(date(2026, 12, 1), date(2026, 12, 1))
    )

    assert result.success is True
    assert levels == ["campaign", "ad"]
    metrics = db.query(AdPerformanceMetric).filter_by(provider="meta_ads").all()
    assert {metric.ad_id for metric in metrics} == {"", "ad-1"}


def test_meta_normalizer_preserves_requested_attribution_window() -> None:
    record = normalize_meta_insights(
        rows=[
            {
                "campaign_id": "campaign-1",
                "campaign_name": "Test",
                "date_start": "2026-12-01",
                "spend": "10.25",
                "actions": [
                    {"action_type": "purchase", "value": "4", "7d_click": "3"},
                ],
                "action_values": [
                    {"action_type": "purchase", "value": "80", "7d_click": "60"},
                ],
            }
        ],
        store_id=uuid.uuid4(),
        connection_id=None,
        ad_account_id="act_1",
    )[0]

    assert record.attributed_conversions == Decimal("3.0")
    assert record.attributed_conversion_value == Decimal("60.00")
    assert record.attribution_window == "7d_click"
    assert record.conversion_actions_json["actions"][0]["value"] == "4"
    assert record.impressions is None
    assert record.clicks is None


def test_meta_normalizer_preserves_unavailable_spend() -> None:
    record = normalize_meta_insights(
        rows=[
            {
                "campaign_id": "campaign-1",
                "date_start": "2026-12-01",
                "impressions": "0",
                "clicks": "0",
            }
        ],
        store_id=uuid.uuid4(),
        connection_id=None,
        ad_account_id="act_1",
    )[0]

    assert record.spend is None
    assert record.impressions == 0
    assert record.clicks == 0


def test_ads_analytics_withholds_totals_when_provider_currencies_are_mixed(db: Session) -> None:
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None
    today = date.today()
    db.add_all(
        [
            AdPerformanceMetric(
                store_id=store.id,
                provider="google_ads",
                ad_account_id="account-1",
                campaign_id="campaign-1",
                campaign_name="Campaign",
                report_date=today,
                spend=Decimal("10.00"),
                currency="USD",
                clicks=10,
                impressions=100,
                attributed_conversion_value=Decimal("50.00"),
            ),
            AdPerformanceMetric(
                store_id=store.id,
                provider="google_ads",
                ad_account_id="account-1",
                campaign_id="campaign-1",
                campaign_name="Campaign",
                report_date=today - timedelta(days=1),
                spend=Decimal("10.00"),
                currency="EUR",
                clicks=10,
                impressions=100,
                attributed_conversion_value=Decimal("50.00"),
            ),
        ]
    )
    db.commit()

    result = AnalyticsEngine(db, store.id).compute_ads_analytics(
        today - timedelta(days=1),
        today,
    )

    assert result.google_ads.currency == "MIXED"
    assert result.google_ads.spend is None
    assert result.google_ads.platform_roas is None
    assert result.total_ad_spend is None
    assert result.store_mer is None
    assert result.campaigns[0].spend is None
    assert all(point.google_ads_spend is None for point in result.daily_trends)


def test_ads_analytics_preserves_unavailable_spend(db: Session) -> None:
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None
    today = date.today()
    db.add(
        AdPerformanceMetric(
            store_id=store.id,
            provider="google_ads",
            ad_account_id="account-1",
            campaign_id="campaign-1",
            campaign_name="Campaign",
            report_date=today,
            spend=None,
            currency="USD",
            clicks=0,
            impressions=0,
        )
    )
    db.commit()

    result = AnalyticsEngine(db, store.id).compute_ads_analytics(today, today)

    assert result.google_ads.spend is None
    assert result.google_ads.cpc is None
    assert result.total_ad_spend is None
    assert result.store_mer is None
    assert result.contribution_profit_after_ad_spend is None
    assert result.campaigns[0].spend is None
    assert result.daily_trends[0].google_ads_spend is None


def test_ads_analytics_does_not_combine_attribution_windows(db: Session) -> None:
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None
    today = date.today()
    db.add_all(
        [
            AdPerformanceMetric(
                store_id=store.id,
                provider="meta_ads",
                ad_account_id="act-1",
                campaign_id="campaign-1",
                campaign_name="Campaign",
                report_date=today,
                spend=Decimal("10.00"),
                currency="USD",
                attributed_conversions=Decimal("3"),
                attributed_conversion_value=Decimal("30"),
                attribution_window="7d_click",
            ),
            AdPerformanceMetric(
                store_id=store.id,
                provider="meta_ads",
                ad_account_id="act-1",
                campaign_id="campaign-1",
                campaign_name="Campaign",
                report_date=today - timedelta(days=1),
                spend=Decimal("10.00"),
                currency="USD",
                attributed_conversions=Decimal("4"),
                attributed_conversion_value=Decimal("40"),
                attribution_window="1d_view",
            ),
        ]
    )
    db.commit()

    result = AnalyticsEngine(db, store.id).compute_ads_analytics(
        today - timedelta(days=1),
        today,
    )

    assert result.meta_ads.spend == Decimal("20.00")
    assert result.meta_ads.attributed_conversions is None
    assert result.meta_ads.attributed_conversion_value is None
    assert result.meta_ads.platform_roas is None
    assert result.campaigns[0].attributed_conversions is None
    assert result.campaigns[0].attributed_conversion_value is None
