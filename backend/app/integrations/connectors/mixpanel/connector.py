"""Mixpanel connector implementing BaseConnector via the Query API."""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.integrations.base import BaseConnector, SyncResult
from app.integrations.connectors.mixpanel.client import (
    MixpanelAuthError,
    MixpanelClient,
    MixpanelClientError,
    MixpanelRateLimitError,
    region_for_base_url,
)
from app.integrations.connectors.mixpanel.normalizer import build_metrics, match_events_to_stages
from app.models.analytics import ExternalAnalyticsMetric
from app.models.connection import DataSourceConnection
from app.models.sync import SyncLog
from app.utils.security import decrypt_token

logger = logging.getLogger(__name__)

INCREMENTAL_LOOKBACK_DAYS = 2
SOURCE_PROPERTY = "utm_source"


class MixpanelConnector(BaseConnector):
    """Mixpanel connector: per-day funnel event counts, overall and by traffic source."""

    provider_name: str = "mixpanel"
    display_name: str = "Mixpanel"
    supported_auth_types: Tuple[str, ...] = ("service_account",)
    requires_endpoint: bool = False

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
        if not self._connection:
            self._connection = self.db.execute(
                select(DataSourceConnection).where(
                    DataSourceConnection.store_id == self.store_id,
                    DataSourceConnection.provider == self.provider_name,
                )
            ).scalar_one_or_none()
        return self._connection

    def _get_client(self) -> MixpanelClient:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token or not conn.provider_property_id:
            raise MixpanelClientError("Mixpanel is not connected for this store.")
        cfg = conn.config_json if isinstance(conn.config_json, dict) else {}
        return MixpanelClient(
            username=str(cfg.get("service_account_username") or ""),
            secret=decrypt_token(conn.encrypted_access_token),
            project_id=conn.provider_property_id,
            region=region_for_base_url(conn.provider_endpoint),
        )

    def test_connection(self) -> bool:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            return False
        try:
            ok = self._get_client().test_connection()
            conn.last_validated_at = datetime.now(timezone.utc)
            if ok and conn.connection_status == "error":
                conn.connection_status = "connected"
            self.db.commit()
            return ok
        except MixpanelAuthError as exc:
            conn.connection_status = "error"
            conn.last_sync_error = str(exc)
            self.db.commit()
            return False
        except MixpanelClientError as exc:
            logger.warning("Mixpanel test_connection failed: %s", exc)
            return False

    def discover_resources(self) -> List[Dict[str, Any]]:
        """The project's event names (a Service Account is tied to the project it was given)."""
        return [{"event_name": name} for name in self._get_client().event_names()]

    def normalize_data(self, raw_data: Any) -> List[ExternalAnalyticsMetric]:
        return []

    def _replace_date_window(
        self,
        metrics: List[ExternalAnalyticsMetric],
        property_id: str,
        start_date: date,
        end_date: date,
    ) -> int:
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
        for metric in metrics:
            self.db.add(metric)
        return len(metrics)

    def _run_sync(self, start_date: date, end_date: date, incremental: bool) -> SyncResult:
        conn = self.get_connection()
        if not conn or conn.connection_status != "connected":
            return SyncResult(success=False, error_message="Mixpanel is not connected.")
        if not conn.provider_property_id:
            return SyncResult(success=False, error_message="No Mixpanel project ID saved.")

        sync_type = "mixpanel_incremental" if incremental else "mixpanel_sync"
        sync_log = SyncLog(
            store_id=self.store_id,
            sync_type=sync_type,
            status="started",
            records_synced=0,
        )
        self.db.add(sync_log)
        self.db.flush()

        try:
            client = self._get_client()
            cfg = dict(conn.config_json or {})
            matched = match_events_to_stages(client.event_names(), cfg.get("event_mapping"))

            overall: Dict[str, Dict[date, int]] = {}
            by_source: Dict[str, Dict[str, Dict[date, int]]] = {}
            events_processed = 0
            for stage, names in matched.items():
                totals: Dict[date, int] = {}
                sources: Dict[str, Dict[date, int]] = {}
                for name in names:
                    for per_day in client.daily_counts(name, start_date, end_date).values():
                        for day, count in per_day.items():
                            totals[day] = totals.get(day, 0) + count
                            events_processed += count
                    segmented = client.daily_counts(
                        name, start_date, end_date, segment_property=SOURCE_PROPERTY
                    )
                    for source, per_day in segmented.items():
                        merged = sources.setdefault(source, {})
                        for day, count in per_day.items():
                            merged[day] = merged.get(day, 0) + count
                overall[stage] = totals
                by_source[stage] = sources

            metrics = build_metrics(
                self.store_id, conn.id, conn.provider_property_id,
                start_date, end_date, overall, by_source,
            )
            records = self._replace_date_window(metrics, conn.provider_property_id, start_date, end_date)

            now_utc = datetime.now(timezone.utc)
            cfg["tracked_stages"] = sorted(matched)
            cfg["last_synced_end_date"] = end_date.isoformat()
            conn.config_json = cfg
            conn.last_sync_at = now_utc
            conn.last_sync_error = None
            sync_log.status = "completed"
            sync_log.records_synced = records
            sync_log.completed_at = now_utc
            self.db.commit()

            return SyncResult(
                success=True,
                records_synced=records,
                details={
                    "events_processed": events_processed,
                    "tracked_stages": sorted(matched),
                    "incremental": incremental,
                },
            )
        except (MixpanelAuthError, MixpanelRateLimitError, MixpanelClientError) as exc:
            logger.error("Mixpanel sync failed: %s", exc)
            self.db.rollback()
            conn = self.get_connection()
            conn.last_sync_error = str(exc)
            if isinstance(exc, MixpanelAuthError):
                conn.connection_status = "error"
            self._fail_log(sync_type, str(exc))
            return SyncResult(success=False, error_message=str(exc))
        except Exception as exc:
            logger.error("Unexpected Mixpanel sync error: %s", exc, exc_info=True)
            self.db.rollback()
            conn = self.get_connection()
            conn.last_sync_error = str(exc)
            self._fail_log(sync_type, str(exc))
            return SyncResult(success=False, error_message=str(exc))

    def _fail_log(self, sync_type: str, message: str) -> None:
        self.db.add(SyncLog(
            store_id=self.store_id,
            sync_type=sync_type,
            status="failed",
            records_synced=0,
            error_message=message,
            completed_at=datetime.now(timezone.utc),
        ))
        self.db.commit()

    def initial_sync(self, date_range: Optional[Tuple[date, date]] = None) -> SyncResult:
        end_d = date_range[1] if date_range else datetime.now(timezone.utc).date()
        start_d = date_range[0] if date_range else (end_d - timedelta(days=30))
        return self._run_sync(start_d, end_d, incremental=False)

    def incremental_sync(self, since: Optional[datetime] = None) -> SyncResult:
        end_d = datetime.now(timezone.utc).date()
        conn = self.get_connection()
        if since is not None:
            start_d = (since - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)).date()
        elif conn and conn.last_sync_at:
            start_d = conn.last_sync_at.date() - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)
        else:
            start_d = end_d - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)
        return self._run_sync(start_d, end_d, incremental=True)

    def get_sync_status(self) -> Dict[str, Any]:
        conn = self.get_connection()
        if not conn:
            return {
                "is_connected": False,
                "connection_status": "disconnected",
                "auth_type": "service_account",
            }
        cfg = conn.config_json if isinstance(conn.config_json, dict) else {}
        return {
            "is_connected": conn.connection_status == "connected",
            "connection_status": conn.connection_status,
            "auth_type": conn.auth_type,
            "region": region_for_base_url(conn.provider_endpoint),
            "provider_endpoint": conn.provider_endpoint,
            "provider_property_id": conn.provider_property_id,
            "provider_property_name": conn.provider_property_name,
            "service_account_username": cfg.get("service_account_username"),
            "last_validated_at": conn.last_validated_at,
            "last_sync_at": conn.last_sync_at,
            "last_sync_error": conn.last_sync_error,
            "event_mapping": cfg.get("event_mapping"),
            "tracked_stages": cfg.get("tracked_stages"),
        }

    def disconnect(self) -> bool:
        conn = self.get_connection()
        if not conn:
            return True
        conn.encrypted_access_token = None
        conn.encrypted_refresh_token = None
        conn.connection_status = "disconnected"
        conn.provider_property_id = None
        conn.provider_property_name = None
        conn.last_sync_error = None
        cfg = dict(conn.config_json or {})
        cfg.pop("service_account_username", None)
        conn.config_json = cfg or None
        self.db.commit()
        return True
