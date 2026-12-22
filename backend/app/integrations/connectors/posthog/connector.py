"""PostHog connector implementing the BaseConnector interface via HogQL Query API."""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.integrations.base import BaseConnector, SyncResult
from app.integrations.connectors.posthog.client import (
    PostHogAuthError,
    PostHogClient,
    PostHogClientError,
    PostHogRateLimitError,
)
from app.integrations.connectors.posthog.normalizer import (
    normalize_hogql_results,
    normalize_posthog_events,
)
from app.integrations.connectors.posthog.queries import (
    build_daily_overall_query,
    build_dimension_query,
    build_product_query,
)
from app.models.analytics import ExternalAnalyticsMetric
from app.models.connection import DataSourceConnection
from app.models.product import Product, ProductVariant
from app.models.sync import SyncLog
from app.utils.security import decrypt_token

logger = logging.getLogger(__name__)

# Lookback window for incremental syncs to capture late-arriving events idempotently
INCREMENTAL_LOOKBACK_DAYS = 2


class PostHogConnector(BaseConnector):
    """PostHog connector using Personal API Key and server-generated HogQL Query API."""

    provider_name: str = "posthog"
    display_name: str = "PostHog"
    supported_auth_types: Tuple[str, ...] = ("personal_api_key", "api_key")
    requires_endpoint: bool = True

    def __init__(
        self,
        db: Session,
        store_id: uuid.UUID,
        connection: Optional[DataSourceConnection] = None,
    ):
        self.db = db
        self.store_id = store_id
        self._connection = connection

    def get_connection(self) -> Optional[DataSourceConnection]:
        """Fetch the current PostHog connection for this store."""
        if not self._connection:
            stmt = select(DataSourceConnection).where(
                DataSourceConnection.store_id == self.store_id,
                DataSourceConnection.provider == self.provider_name,
            )
            self._connection = self.db.execute(stmt).scalar_one_or_none()
        return self._connection

    def _get_client(self) -> PostHogClient:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            raise PostHogClientError("PostHog is not connected for this store.")
        api_key = decrypt_token(conn.encrypted_access_token)
        endpoint = conn.provider_endpoint or "https://us.posthog.com"
        return PostHogClient(api_key=api_key, endpoint=endpoint)

    def validate_credentials(self, credentials: Optional[Dict[str, Any]] = None) -> bool:
        """Validate provided or stored Personal API Key (project:read & query:read)."""
        if credentials:
            api_key = credentials.get("api_key", "")
            endpoint = credentials.get("endpoint") or "https://us.posthog.com"
            client = PostHogClient(api_key=api_key, endpoint=endpoint)
            return client.test_connection(project_id=credentials.get("project_id"))
        return self.test_connection()

    def test_connection(self) -> bool:
        """Validate stored PostHog credentials."""
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            return False
        try:
            client = self._get_client()
            ok = client.test_connection(project_id=conn.provider_property_id)
            conn.last_validated_at = datetime.now(timezone.utc)
            if ok and conn.connection_status == "error":
                conn.connection_status = "connected"
            self.db.commit()
            return ok
        except PostHogAuthError as exc:
            conn.connection_status = "error"
            conn.last_sync_error = str(exc)
            self.db.commit()
            return False
        except PostHogClientError as exc:
            logger.warning("PostHog test_connection failed: %s", exc)
            return False

    def discover_resources(self) -> List[Dict[str, Any]]:
        """Discover accessible PostHog projects."""
        client = self._get_client()
        return client.list_projects()

    def validate_project(self, project_id: str) -> bool:
        """Verify the saved API key can query the requested PostHog project."""
        if not project_id.isdigit():
            raise ValueError("PostHog project ID must contain only digits.")
        return self._get_client().test_connection(project_id=project_id)

    def _build_product_lookup(self) -> Dict[str, uuid.UUID]:
        """Build lookup from external Shopify/product/variant IDs to internal Product.id."""
        lookup: Dict[str, uuid.UUID] = {}
        products = self.db.execute(
            select(Product).where(Product.store_id == self.store_id)
        ).scalars().all()
        for prod in products:
            if prod.shopify_product_id:
                lookup[str(prod.shopify_product_id)] = prod.id
            if prod.handle:
                lookup[str(prod.handle)] = prod.id

        variants = self.db.execute(
            select(ProductVariant)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(Product.store_id == self.store_id)
        ).scalars().all()
        for var in variants:
            if var.shopify_variant_id:
                lookup[str(var.shopify_variant_id)] = var.product_id
            if var.sku:
                lookup[str(var.sku)] = var.product_id

        return lookup

    def normalize_data(self, raw_data: Any) -> List[ExternalAnalyticsMetric]:
        """Normalize raw PostHog events or HogQL payloads into ExternalAnalyticsMetric rows."""
        conn = self.get_connection()
        custom_mapping = None
        if conn and isinstance(conn.config_json, dict):
            custom_mapping = conn.config_json.get("event_mapping")
        if isinstance(raw_data, list):
            return normalize_posthog_events(raw_data, self.store_id, custom_mapping=custom_mapping)
        if isinstance(raw_data, dict):
            metrics, _ = normalize_hogql_results(
                store_id=self.store_id,
                connection_id=conn.id if conn else None,
                provider_property_id=conn.provider_property_id if conn and conn.provider_property_id else "",
                overall_payload=raw_data.get("overall", {}),
                device_payload=raw_data.get("device"),
                source_payload=raw_data.get("source"),
                product_payload=raw_data.get("product"),
                product_lookup=self._build_product_lookup(),
            )
            return metrics
        return []

    def _replace_date_window(
        self,
        metrics: List[ExternalAnalyticsMetric],
        property_id: str,
        start_date: date,
        end_date: date,
    ) -> int:
        """Idempotently replace daily aggregates for the synced date range & property."""
        existing = self.db.execute(
            select(ExternalAnalyticsMetric).where(
                and_(
                    ExternalAnalyticsMetric.store_id == self.store_id,
                    ExternalAnalyticsMetric.provider == self.provider_name,
                    ExternalAnalyticsMetric.provider_property_id == property_id,
                    ExternalAnalyticsMetric.report_date >= start_date,
                    ExternalAnalyticsMetric.report_date <= end_date,
                )
            )
        ).scalars().all()
        for old_row in existing:
            self.db.delete(old_row)
        self.db.flush()

        for m in metrics:
            self.db.add(m)
        return len(metrics)

    def _run_hogql_sync(
        self,
        start_date: date,
        end_date: date,
        incremental: bool = False,
    ) -> SyncResult:
        conn = self.get_connection()
        if not conn or conn.connection_status != "connected":
            return SyncResult(success=False, error_message="PostHog is not connected.")
        if not conn.provider_property_id:
            return SyncResult(success=False, error_message="No PostHog project selected.")

        sync_log = SyncLog(
            store_id=self.store_id,
            sync_type="posthog_incremental" if incremental else "posthog_sync",
            status="started",
            records_synced=0,
        )
        self.db.add(sync_log)
        self.db.flush()

        try:
            client = self._get_client()
            cfg = dict(conn.config_json or {})
            event_mapping = cfg.get("event_mapping")
            prop_mapping = cfg.get("property_mapping") or {}

            overall_q = build_daily_overall_query(start_date, end_date, custom_mapping=event_mapping)
            device_q = build_dimension_query(start_date, end_date, "device", custom_mapping=event_mapping)
            source_q = build_dimension_query(start_date, end_date, "source", custom_mapping=event_mapping)
            product_q = build_product_query(
                start_date,
                end_date,
                custom_mapping=event_mapping,
                product_id_property=prop_mapping.get("product_id_property"),
                variant_id_property=prop_mapping.get("variant_id_property"),
            )

            overall_res = client.run_hogql_query(conn.provider_property_id, overall_q)
            device_res = client.run_hogql_query(conn.provider_property_id, device_q)
            source_res = client.run_hogql_query(conn.provider_property_id, source_q)
            product_res = client.run_hogql_query(conn.provider_property_id, product_q)

            metrics, supports_product_level = normalize_hogql_results(
                store_id=self.store_id,
                connection_id=conn.id,
                provider_property_id=conn.provider_property_id,
                overall_payload=overall_res,
                device_payload=device_res,
                source_payload=source_res,
                product_payload=product_res,
                product_lookup=self._build_product_lookup(),
            )

            records_count = self._replace_date_window(
                metrics,
                property_id=conn.provider_property_id,
                start_date=start_date,
                end_date=end_date,
            )

            now_utc = datetime.now(timezone.utc)
            cfg["supports_product_level"] = supports_product_level
            cfg["last_synced_end_date"] = end_date.isoformat()
            conn.config_json = cfg
            conn.last_sync_at = now_utc
            conn.last_sync_error = None

            sync_log.status = "completed"
            sync_log.records_synced = records_count
            sync_log.completed_at = now_utc
            self.db.commit()

            return SyncResult(
                success=True,
                records_synced=records_count,
                details={
                    "events_processed": len(overall_res.get("results") or []),
                    "project_id": conn.provider_property_id,
                    "incremental": incremental,
                    "supports_product_level": supports_product_level,
                    "query_mode": "hogql",
                },
            )
        except (PostHogAuthError, PostHogRateLimitError, PostHogClientError, ValueError) as exc:
            logger.error("PostHog HogQL sync failed: %s", exc)
            conn.last_sync_error = str(exc)
            if isinstance(exc, PostHogAuthError):
                conn.connection_status = "error"
            sync_log.status = "failed"
            sync_log.error_message = str(exc)
            sync_log.completed_at = datetime.now(timezone.utc)
            self.db.commit()
            return SyncResult(success=False, error_message=str(exc))
        except Exception as exc:
            logger.error("Unexpected PostHog sync error: %s", exc, exc_info=True)
            conn.last_sync_error = str(exc)
            sync_log.status = "failed"
            sync_log.error_message = str(exc)
            sync_log.completed_at = datetime.now(timezone.utc)
            self.db.commit()
            return SyncResult(success=False, error_message=str(exc))

    def initial_sync(
        self, date_range: Optional[Tuple[date, date]] = None
    ) -> SyncResult:
        """Run an initial PostHog HogQL sync over the given UTC date range (default 30 days)."""
        end_d = date_range[1] if date_range else datetime.now(timezone.utc).date()
        start_d = date_range[0] if date_range else (end_d - timedelta(days=30))
        return self._run_hogql_sync(start_date=start_d, end_date=end_d, incremental=False)

    def incremental_sync(
        self, since: Optional[datetime] = None
    ) -> SyncResult:
        """Sync PostHog aggregates with a lookback window for late-arriving events."""
        end_d = datetime.now(timezone.utc).date()
        if since is not None:
            start_d = (since - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)).date()
        else:
            conn = self.get_connection()
            if conn and conn.last_sync_at:
                start_d = conn.last_sync_at.date() - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)
            else:
                start_d = end_d - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)

        return self._run_hogql_sync(start_date=start_d, end_date=end_d, incremental=True)

    def get_sync_status(self) -> Dict[str, Any]:
        """Return sanitized PostHog connection and sync status (never exposes credentials)."""
        conn = self.get_connection()
        if not conn:
            return {
                "is_connected": False,
                "connection_status": "disconnected",
                "auth_type": "personal_api_key",
                "provider_endpoint": None,
                "provider_property_id": None,
                "provider_property_name": None,
                "last_validated_at": None,
                "last_sync_at": None,
                "last_sync_error": None,
                "event_mapping": None,
                "property_mapping": None,
                "supports_product_level": False,
            }

        cfg = conn.config_json if isinstance(conn.config_json, dict) else {}
        return {
            "is_connected": conn.connection_status == "connected",
            "connection_status": conn.connection_status,
            "auth_type": conn.auth_type,
            "provider_endpoint": conn.provider_endpoint,
            "provider_property_id": conn.provider_property_id,
            "provider_property_name": conn.provider_property_name,
            "last_validated_at": conn.last_validated_at,
            "last_sync_at": conn.last_sync_at,
            "last_sync_error": conn.last_sync_error,
            "event_mapping": cfg.get("event_mapping"),
            "property_mapping": cfg.get("property_mapping"),
            "supports_product_level": bool(cfg.get("supports_product_level", False)),
        }

    def disconnect(self) -> bool:
        """Clear encrypted credentials and mark PostHog disconnected."""
        conn = self.get_connection()
        if not conn:
            return True
        conn.encrypted_access_token = None
        conn.encrypted_refresh_token = None
        conn.connection_status = "disconnected"
        conn.provider_property_id = None
        conn.provider_property_name = None
        conn.last_sync_error = None
        self.db.commit()
        return True
