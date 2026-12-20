"""Tests for hardened PostHog connector: HogQL Query API, SSRF, auth scopes, and product mapping."""

from __future__ import annotations

import socket
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.posthog import (
    connect_posthog,
    disconnect_posthog,
    get_posthog_status,
    list_available_providers,
    list_posthog_projects,
    select_posthog_project,
    trigger_posthog_sync,
)
from app.engine.analytics_engine import AnalyticsEngine
from app.integrations.base import SyncResult
from app.integrations.connectors.posthog.client import (
    PostHogAuthError,
    PostHogClient,
    PostHogClientError,
    PostHogPermissionError,
    PostHogRateLimitError,
    normalize_posthog_endpoint,
    validate_posthog_key_format,
)
from app.integrations.connectors.posthog.normalizer import normalize_posthog_events
from app.integrations.connectors.posthog.queries import (
    build_daily_overall_query,
    build_product_query,
    validate_event_name,
    validate_property_key,
)
from app.integrations.connectors.posthog.schemas import (
    PostHogConnectRequest,
    PostHogProjectSelectRequest,
    PostHogSyncRequest,
)
from app.integrations.registry import ConnectorRegistry
from app.models.analytics import ExternalAnalyticsMetric, GA4Metric
from app.models.connection import DataSourceConnection
from app.models.merchant import Merchant
from app.models.order import Order
from app.models.product import Product, ProductVariant
from app.models.store import ConnectedStore
from app.utils.security import decrypt_token, hash_password


def _create_merchant_and_store(
    db: Session, email: str, domain: str
) -> tuple[Merchant, ConnectedStore]:
    merchant = Merchant(
        email=email,
        password_hash=hash_password("TestPass123!"),
        name="Test Merchant",
        is_demo=False,
    )
    db.add(merchant)
    db.flush()

    store = ConnectedStore(
        merchant_id=merchant.id,
        platform="shopify",
        shop_domain=domain,
        is_active=True,
        data_source="shopify",
    )
    db.add(store)
    db.commit()
    db.refresh(merchant)
    db.refresh(store)
    return merchant, store


def test_registry_and_ssrf_endpoint_security() -> None:
    """Verify SSRF protections block private, loopback, metadata IPs, DNS rebinding, and redirects."""
    assert "ga4" in ConnectorRegistry.list_providers()
    assert "posthog" in ConnectorRegistry.list_providers()

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        assert normalize_posthog_endpoint("https://eu.posthog.com/", allow_localhost=False) == "https://eu.posthog.com"

    # Block cloud metadata, private, loopback in production
    with pytest.raises(PostHogClientError):
        normalize_posthog_endpoint("https://169.254.169.254/latest/meta-data", allow_localhost=False)
    with pytest.raises(PostHogClientError):
        normalize_posthog_endpoint("https://10.0.0.5", allow_localhost=False)
    with pytest.raises(PostHogClientError):
        normalize_posthog_endpoint("http://localhost:8000", allow_localhost=False)
    with pytest.raises(PostHogClientError):
        normalize_posthog_endpoint("https://user:pass@us.posthog.com", allow_localhost=False)

    # Allow localhost only when explicitly permitted for local dev
    assert normalize_posthog_endpoint("http://localhost:8000", allow_localhost=True) == "http://localhost:8000"

    # Block hostname resolving to private/metadata IP via DNS
    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))]):
        with pytest.raises(PostHogClientError):
            normalize_posthog_endpoint("https://evil.internal.example", allow_localhost=False)


def test_posthog_auth_token_types_and_scopes(db: Session) -> None:
    """Reject phc_ ingestion tokens, phs_ project secret keys, and missing query:read scope."""
    with pytest.raises(PostHogAuthError):
        validate_posthog_key_format("phc_public_ingestion_token_123")
    with pytest.raises(PostHogAuthError):
        validate_posthog_key_format("phs_project_secret_key_123")
    assert validate_posthog_key_format("phx_personal_api_key_123") == "phx_personal_api_key_123"

    _, store = _create_merchant_and_store(db, "ph_scope@test.com", "ph-scope.myshopify.com")
    mock_403 = MagicMock(status_code=403, text="Missing query:read scope", headers={})
    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        with patch("httpx.Client.request", return_value=mock_403):
            with pytest.raises(HTTPException) as exc_info:
                connect_posthog(
                    payload=PostHogConnectRequest(api_key="phx_no_scope_12345"),
                    store=store,
                    db=db,
                )
    assert exc_info.value.status_code == 403
    assert "lacks required permissions" in exc_info.value.detail


def test_posthog_real_projects_response_validates_project_query_id() -> None:
    """Use PostHog's real projects envelope and query the returned project_id."""
    projects_response = {
        "count": 1,
        "results": [
            {
                "id": 91,
                "project_id": 621,
                "name": "Main Shop",
            }
        ],
    }
    query_response = {"columns": [], "results": []}
    mock_responses = [
        MagicMock(
            status_code=200,
            json=MagicMock(return_value=projects_response),
            headers={},
            text="",
        ),
        MagicMock(
            status_code=200,
            json=MagicMock(return_value=query_response),
            headers={},
            text="",
        ),
    ]

    with patch(
        "socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))],
    ):
        client = PostHogClient(
            api_key="phx_real_shape_key_12345",
            endpoint="https://us.posthog.com/",
        )
        with patch("httpx.Client.request", side_effect=mock_responses) as request:
            assert client.test_connection() is True

    calls = request.call_args_list
    assert calls[0].args[:2] == ("GET", "https://us.posthog.com/api/projects/")
    assert calls[1].args[:2] == (
        "POST",
        "https://us.posthog.com/api/projects/621/query/",
    )
    assert calls[1].kwargs["json"] == {
        "query": {"kind": "HogQLQuery", "query": "SELECT 1"}
    }


def test_posthog_project_discovery_follows_all_pages() -> None:
    pages = [
        {
            "results": [{"id": 1, "project_id": 11, "name": "First"}],
            "next": "https://us.posthog.com/api/projects/?offset=1",
        },
        {"results": [{"id": 2, "project_id": 22, "name": "Second"}], "next": None},
    ]

    with patch(
        "socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))],
    ):
        client = PostHogClient(api_key="phx_pagination_key_123")
        with patch.object(client, "_request", side_effect=pages) as request:
            projects = client.list_projects()

    assert [project["project_id"] for project in projects] == ["11", "22"]
    assert request.call_args_list[1].args[1] == "/api/projects/?offset=1"


def test_posthog_rejects_project_pagination_to_another_host() -> None:
    with patch(
        "socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))],
    ):
        client = PostHogClient(api_key="phx_pagination_key_123")
        with patch.object(
            client,
            "_request",
            return_value={
                "results": [{"id": 1, "project_id": 11, "name": "First"}],
                "next": "https://attacker.example/api/projects/?offset=1",
            },
        ):
            with pytest.raises(PostHogClientError, match="unexpected endpoint"):
                client.list_projects()


def test_posthog_event_timestamps_are_utc_and_invalid_dates_fail() -> None:
    metric = normalize_posthog_events(
        [
            {
                "event": "$pageview",
                "timestamp": "2026-01-02T00:30:00+02:00",
                "distinct_id": "visitor-1",
            }
        ],
        store_id=uuid.uuid4(),
    )[0]
    assert metric.report_date == date(2026, 1, 1)

    with pytest.raises(ValueError, match="Invalid PostHog event timestamp"):
        normalize_posthog_events(
            [{"event": "$pageview", "timestamp": "invalid"}],
            store_id=uuid.uuid4(),
        )


def test_posthog_validation_tries_projects_until_query_is_allowed() -> None:
    """A forbidden first project must not prevent validation against another accessible project."""
    projects_response = {
        "count": 2,
        "results": [
            {"id": 91, "project_id": 91, "name": "Restricted"},
            {"id": 774110, "project_id": 774110, "name": "Main Shop"},
        ],
    }
    mock_responses = [
        MagicMock(
            status_code=200,
            json=MagicMock(return_value=projects_response),
            headers={},
            text="",
        ),
        MagicMock(
            status_code=403,
            reason_phrase="Forbidden",
            headers={},
            text="Project access denied",
        ),
        MagicMock(
            status_code=200,
            json=MagicMock(return_value={"columns": [], "results": []}),
            headers={},
            text="",
        ),
    ]

    with patch(
        "socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))],
    ):
        client = PostHogClient(api_key="phx_multiple_projects_key_123")
        with patch("httpx.Client.request", side_effect=mock_responses) as request:
            assert client.test_connection() is True

    calls = request.call_args_list
    assert calls[1].args[:2] == (
        "POST",
        "https://us.posthog.com/api/projects/91/query/",
    )
    assert calls[2].args[:2] == (
        "POST",
        "https://us.posthog.com/api/projects/774110/query/",
    )


@pytest.mark.parametrize(
    ("status_code", "reason", "error_type", "message"),
    [
        (401, "Unauthorized", PostHogAuthError, "Invalid or expired"),
        (403, "Forbidden", PostHogPermissionError, "lacks required permissions"),
        (400, "Bad Request", PostHogClientError, r"PostHog API error \(400\)"),
    ],
)
def test_posthog_http_failures_keep_status_classification_and_safe_logs(
    status_code: int,
    reason: str,
    error_type: type[Exception],
    message: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Log the upstream status/reason without exposing credentials or conflating errors."""
    api_key = "phx_failure_key_12345"
    response = MagicMock(
        status_code=status_code,
        reason_phrase=reason,
        headers={},
        text="Upstream response body",
    )

    with patch(
        "socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))],
    ):
        client = PostHogClient(api_key=api_key)
        with patch("httpx.Client.request", return_value=response):
            with pytest.raises(error_type, match=message):
                client.list_projects()

    assert f"http_status={status_code}" in caplog.text
    assert f"reason={reason}" in caplog.text
    assert f"exception={error_type.__name__}" in caplog.text
    assert api_key not in caplog.text
    if status_code != 403:
        assert "lacks required permissions" not in caplog.text


def test_posthog_redirects_blocked() -> None:
    """Ensure HTTP redirects are disabled and rejected to prevent SSRF bypasses."""
    mock_302 = MagicMock(status_code=302, headers={"Location": "http://169.254.169.254/"}, text="")
    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        client = PostHogClient(api_key="phx_redir_key_12345")
        with patch("httpx.Client.request", return_value=mock_302):
            with pytest.raises(PostHogClientError, match="redirect"):
                client.list_projects()


def test_hogql_injection_prevention() -> None:
    """Untrusted event names or property keys with SQL/HogQL syntax must be rejected."""
    with pytest.raises(ValueError):
        validate_event_name("pageview'); DROP TABLE events; --")
    with pytest.raises(ValueError):
        validate_property_key("product_id) OR 1=1--")

    q = build_daily_overall_query(date(2026, 11, 1), date(2026, 11, 7), {"product_views": "custom_pdp_view"})
    assert "toDate(toTimeZone(timestamp, 'UTC'))" in q
    assert "'custom_pdp_view'" in q


def test_posthog_authentication_and_credential_security(db: Session) -> None:
    """Verify valid Personal API Key is encrypted at rest and never returned in responses."""
    _, store = _create_merchant_and_store(db, "ph_auth@test.com", "ph-auth.myshopify.com")
    raw_key = "phx_super_secret_personal_api_key_12345"

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        with patch.object(PostHogClient, "test_connection", return_value=True):
            res = connect_posthog(
                payload=PostHogConnectRequest(
                    api_key=raw_key,
                    endpoint="https://eu.posthog.com",
                    auth_type="personal_api_key",
                ),
                store=store,
                db=db,
            )

    assert res.is_connected is True
    assert res.provider_endpoint == "https://eu.posthog.com"
    assert raw_key not in res.model_dump_json()

    conn = db.execute(
        select(DataSourceConnection).where(
            DataSourceConnection.store_id == store.id,
            DataSourceConnection.provider == "posthog",
        )
    ).scalar_one()
    assert conn.encrypted_access_token is not None
    assert raw_key not in conn.encrypted_access_token
    assert decrypt_token(conn.encrypted_access_token) == raw_key

    assert raw_key not in get_posthog_status(store=store, db=db).model_dump_json()
    assert raw_key not in str(list_available_providers(store=store, db=db))


def test_posthog_sync_forwards_historical_date_range(
    db: Session,
) -> None:
    _, store = _create_merchant_and_store(db, "ph_history@test.com", "ph-history.myshopify.com")
    connection = DataSourceConnection(
        store_id=store.id,
        provider="posthog",
        auth_type="api_key",
        encrypted_access_token="encrypted-test-token",
        connection_status="connected",
        provider_property_id="55",
    )
    db.add(connection)
    db.commit()
    connector = MagicMock()
    connector.get_connection.return_value = connection
    connector.initial_sync.return_value = SyncResult(success=True, records_synced=1)
    start_date = date(2025, 1, 1)
    end_date = date(2025, 1, 14)

    with patch("app.api.posthog.PostHogConnector", return_value=connector):
        response = trigger_posthog_sync(
            store=store,
            db=db,
            payload=PostHogSyncRequest(start_date=start_date, end_date=end_date),
        )

    assert response.success is True
    connector.initial_sync.assert_called_once_with(date_range=(start_date, end_date))


def test_posthog_hogql_sync_product_mapping_and_incremental_lookback(db: Session) -> None:
    """Verify HogQL sync, product/variant mapping, unmapped safety, and idempotent lookback."""
    _, store = _create_merchant_and_store(db, "ph_sync@test.com", "ph-sync.myshopify.com")
    prod = Product(
        store_id=store.id,
        shopify_product_id="sh_prod_100",
        title="Hydrating Serum",
        handle="hydrating-serum",
        status="active",
        price=Decimal("45.00"),
    )
    db.add(prod)
    db.flush()
    db.add(
        ProductVariant(
            product_id=prod.id,
            shopify_variant_id="sh_var_200",
            sku="SERUM-30ML",
            inventory_quantity=20,
            available=True,
        )
    )
    db.commit()

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        with patch.object(PostHogClient, "test_connection", return_value=True):
            connect_posthog(
                payload=PostHogConnectRequest(api_key="phx_sync_key_123456"),
                store=store,
                db=db,
            )
        with patch(
            "app.integrations.connectors.posthog.connector.PostHogConnector.validate_project",
            return_value=True,
        ):
            select_posthog_project(
                payload=PostHogProjectSelectRequest(
                    project_id="55",
                    project_name="Main Shop",
                    event_mapping={"product_views": "pdp_opened"},
                    property_mapping={"product_id_property": "prod_ref"},
                ),
                store=store,
                db=db,
            )

        today_str = datetime.now(timezone.utc).date().isoformat()
        overall_payload = {
            "columns": [
                "report_date", "users", "sessions", "session_id_events",
                "page_views", "product_views", "add_to_carts", "checkouts", "purchases",
            ],
            "results": [[today_str, 120, 95, 95, 300, 110, 18, 0, 0]],
        }
        device_payload = {
            "columns": [
                "report_date", "dimension_value", "users", "sessions", "session_id_events",
                "page_views", "product_views", "add_to_carts", "checkouts", "purchases",
            ],
            "results": [[today_str, "mobile", 80, 65, 65, 200, 75, 12, 0, 0]],
        }
        source_payload = {
            "columns": [
                "report_date", "dimension_value", "users", "sessions", "session_id_events",
                "page_views", "product_views", "add_to_carts", "checkouts", "purchases",
            ],
            "results": [[today_str, "meta", 60, 50, 50, 150, 55, 10, 0, 0]],
        }
        product_payload = {
            "columns": [
                "report_date", "external_product_id", "external_variant_id",
                "users", "sessions", "session_id_events",
                "product_views", "add_to_carts", "checkouts", "purchases",
            ],
            "results": [
                [today_str, "sh_prod_100", "", 50, 45, 45, 50, 10, 0, 0],
                [today_str, "unknown_ext_999", "", 10, 8, 8, 10, 1, 0, 0],
            ],
        }

        with patch.object(
            PostHogClient,
            "run_hogql_query",
            side_effect=[overall_payload, device_payload, source_payload, product_payload],
        ):
            sync_res = trigger_posthog_sync(
                store=store,
                db=db,
                payload=PostHogSyncRequest(days=7, incremental=False),
            )

        assert sync_res.success is True
        assert sync_res.records_synced == 5

        mapped_row = db.execute(
            select(ExternalAnalyticsMetric).where(
                ExternalAnalyticsMetric.store_id == store.id,
                ExternalAnalyticsMetric.dimension_type == "product",
                ExternalAnalyticsMetric.mapping_level == "product_mapped",
            )
        ).scalar_one()
        assert mapped_row.product_id == prod.id
        assert mapped_row.product_views == 50

        unmapped_row = db.execute(
            select(ExternalAnalyticsMetric).where(
                ExternalAnalyticsMetric.store_id == store.id,
                ExternalAnalyticsMetric.dimension_type == "product",
                ExternalAnalyticsMetric.mapping_level == "unmapped_product",
            )
        ).scalar_one()
        assert unmapped_row.product_id is None

        # Incremental sync with lookback replaces day idempotently (no double counting)
        overall_updated = {
            "columns": overall_payload["columns"],
            "results": [[today_str, 125, 100, 100, 310, 115, 20, 0, 0]],
        }
        with patch.object(
            PostHogClient,
            "run_hogql_query",
            side_effect=[overall_updated, device_payload, source_payload, product_payload],
        ):
            inc_res = trigger_posthog_sync(
                store=store,
                db=db,
                payload=PostHogSyncRequest(days=7, incremental=True),
            )
        assert inc_res.success is True
        overall_row = db.execute(
            select(ExternalAnalyticsMetric).where(
                ExternalAnalyticsMetric.store_id == store.id,
                ExternalAnalyticsMetric.dimension_type == "overall",
            )
        ).scalar_one()
        assert overall_row.product_views == 115
        assert overall_row.checkouts is None


def test_posthog_missing_sessions_not_inferred_from_distinct_id(db: Session) -> None:
    """When $session_id is absent, sessions must be None (unavailable), never inferred from users."""
    _, store = _create_merchant_and_store(db, "ph_miss@test.com", "ph-miss.myshopify.com")
    today_d = datetime.now(timezone.utc).date()

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        with patch.object(PostHogClient, "test_connection", return_value=True):
            connect_posthog(payload=PostHogConnectRequest(api_key="phx_miss_key_123456"), store=store, db=db)
        with patch(
            "app.integrations.connectors.posthog.connector.PostHogConnector.validate_project",
            return_value=True,
        ):
            select_posthog_project(
                payload=PostHogProjectSelectRequest(project_id="77", project_name="Minimal"),
                store=store,
                db=db,
            )

        overall_no_sess = {
            "columns": [
                "report_date", "users", "sessions", "session_id_events",
                "page_views", "product_views", "add_to_carts", "checkouts", "purchases",
            ],
            "results": [[today_d.isoformat(), 42, 0, 0, 80, 0, 0, 0, 0]],
        }
        empty = {"columns": [], "results": []}
        with patch.object(
            PostHogClient,
            "run_hogql_query",
            side_effect=[overall_no_sess, empty, empty, empty],
        ):
            trigger_posthog_sync(store=store, db=db, payload=PostHogSyncRequest(days=7))

    row = db.execute(
        select(ExternalAnalyticsMetric).where(
            ExternalAnalyticsMetric.store_id == store.id,
            ExternalAnalyticsMetric.dimension_type == "overall",
        )
    ).scalar_one()
    assert row.users == 42
    assert row.sessions is None
    assert row.add_to_carts is None

    engine = AnalyticsEngine(db, store.id)
    overview = engine.compute_overview_kpis(today_d - timedelta(days=7), today_d, data_source="posthog")
    assert overview.data_coverage is not None
    assert overview.data_coverage.sessions_available is False
    assert "sessions" in overview.data_coverage.missing_metrics


def test_external_analytics_metric_uniqueness_constraint(db: Session) -> None:
    """Database unique constraint must prevent duplicate rows for same store/provider/property/date/dimension."""
    _, store = _create_merchant_and_store(db, "ph_uniq@test.com", "ph-uniq.myshopify.com")
    today_d = date.today()
    db.add(
        ExternalAnalyticsMetric(
            store_id=store.id,
            provider="posthog",
            provider_property_id="55",
            report_date=today_d,
            dimension_type="overall",
            dimension_value="",
            users=10,
        )
    )
    db.commit()

    db.add(
        ExternalAnalyticsMetric(
            store_id=store.id,
            provider="posthog",
            provider_property_id="55",
            report_date=today_d,
            dimension_type="overall",
            dimension_value="",
            users=20,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_posthog_rate_limit_and_tenant_isolation(db: Session) -> None:
    """Verify HTTP 429 handling and cross-merchant tenant isolation."""
    mock_429 = MagicMock(status_code=429, headers={"Retry-After": "0"}, text="Rate limit")
    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        client = PostHogClient(api_key="phx_rate_key_12345", max_rate_limit_retries=1)
        with patch("httpx.Client.request", return_value=mock_429):
            with patch("time.sleep", return_value=None):
                with pytest.raises(PostHogRateLimitError):
                    client.list_projects()

    _, store_a = _create_merchant_and_store(db, "ph_a@test.com", "ph-a.myshopify.com")
    _, store_b = _create_merchant_and_store(db, "ph_b@test.com", "ph-b.myshopify.com")

    with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("34.120.1.5", 443))]):
        with patch.object(PostHogClient, "test_connection", return_value=True):
            connect_posthog(payload=PostHogConnectRequest(api_key="phx_tenant_a_key_123"), store=store_a, db=db)

    assert get_posthog_status(store=store_b, db=db).is_connected is False
    with pytest.raises(HTTPException) as exc_info:
        list_posthog_projects(store=store_b, db=db)
    assert exc_info.value.status_code == 400

    disconnect_posthog(store=store_a, db=db)
    assert get_posthog_status(store=store_a, db=db).is_connected is False


def test_cross_provider_source_reconciliation(db: Session) -> None:
    """Shopify, GA4, and PostHog coexist without double-counting revenue or orders."""
    _, store = _create_merchant_and_store(db, "ph_recon@test.com", "ph-recon.myshopify.com")
    today_d = date.today()
    now_dt = datetime.now(timezone.utc)

    db.add(
        Order(
            store_id=store.id,
            shopify_order_id="ord-1",
            order_number="1001",
            total_price=Decimal("250.00"),
            subtotal_price=Decimal("250.00"),
            financial_status="paid",
            order_date=now_dt,
        )
    )
    db.add(
        GA4Metric(
            store_id=store.id,
            report_date=today_d,
            dimension_type="overall",
            sessions=500,
            users=450,
            page_views=900,
            product_views=400,
            add_to_carts=40,
            checkouts=15,
            purchases=99,
            revenue=Decimal("9999.00"),
        )
    )
    db.add(
        ExternalAnalyticsMetric(
            store_id=store.id,
            provider="posthog",
            provider_property_id="55",
            report_date=today_d,
            dimension_type="overall",
            dimension_value="",
            sessions=200,
            users=180,
            page_views=350,
            product_views=180,
            add_to_carts=25,
            checkouts=10,
            purchases=50,
        )
    )
    db.commit()

    engine = AnalyticsEngine(db, store.id)
    ph_ov = engine.compute_overview_kpis(today_d - timedelta(days=7), today_d, data_source="posthog")
    assert ph_ov.data_source == "posthog"
    assert ph_ov.total_sessions == 200
    assert ph_ov.total_orders == 1
    assert ph_ov.revenue == Decimal("250.00")
    assert set(ph_ov.data_coverage.available_sources) == {"shopify", "ga4", "posthog"}
