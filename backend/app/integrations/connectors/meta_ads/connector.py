"""Meta Ads connector implementing BaseConnector."""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.integrations.base import BaseConnector, SyncResult
from app.integrations.connectors.meta_ads.client import (
    MetaAdsAuthError,
    MetaAdsClient,
    MetaAdsClientError,
    MetaAdsRateLimitError,
)
from app.integrations.connectors.meta_ads.normalizer import normalize_meta_insights
from app.integrations.connectors.meta_ads.oauth import revoke_permissions
from app.models.ads import AdPerformanceMetric
from app.models.connection import DataSourceConnection
from app.models.sync import SyncLog
from app.utils.security import decrypt_token

logger = logging.getLogger(__name__)

INCREMENTAL_LOOKBACK_DAYS = 3


class MetaAdsConnector(BaseConnector):
    """Read-only Meta Ads connector using OAuth 2.0 (ads_read) and Insights API v27.0."""

    provider_name: str = "meta_ads"
    display_name: str = "Meta Ads"
    supported_auth_types: Tuple[str, ...] = ("oauth",)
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
            stmt = select(DataSourceConnection).where(
                DataSourceConnection.store_id == self.store_id,
                DataSourceConnection.provider == self.provider_name,
            )
            self._connection = self.db.execute(stmt).scalar_one_or_none()
        return self._connection

    def _get_valid_token(self) -> str:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            raise MetaAdsAuthError("Meta Ads is not connected for this store.")
        if conn.token_expiry:
            now_utc = datetime.now(timezone.utc)
            exp = conn.token_expiry if conn.token_expiry.tzinfo else conn.token_expiry.replace(tzinfo=timezone.utc)
            if exp <= now_utc:
                conn.connection_status = "expired"
                conn.last_sync_error = "Meta access token expired. Please reconnect."
                self.db.commit()
                raise MetaAdsAuthError("Meta Ads token expired. Please reauthorize.")
        return decrypt_token(conn.encrypted_access_token)

    def _get_client(self) -> MetaAdsClient:
        return MetaAdsClient(access_token=self._get_valid_token())

    def test_connection(self) -> bool:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            return False
        try:
            client = self._get_client()
            client.discover_ad_accounts()
            conn.last_validated_at = datetime.now(timezone.utc)
            conn.connection_status = "connected"
            self.db.commit()
            return True
        except MetaAdsAuthError as exc:
            conn.connection_status = "expired" if "expired" in str(exc).lower() else "error"
            conn.last_sync_error = str(exc)
            self.db.commit()
            return False
        except MetaAdsClientError as exc:
            logger.warning("Meta Ads test_connection failed: %s", exc)
            conn.connection_status = "error"
            conn.last_sync_error = str(exc)
            self.db.commit()
            return False

    def discover_resources(self) -> List[Dict[str, Any]]:
        return self._get_client().discover_ad_accounts()

    def normalize_data(self, raw_data: Any) -> List[AdPerformanceMetric]:
        conn = self.get_connection()
        cfg = conn.config_json if conn and isinstance(conn.config_json, dict) else {}
        acct_id = conn.provider_property_id if conn and conn.provider_property_id else ""
        rows = raw_data if isinstance(raw_data, list) else []
        return normalize_meta_insights(
            rows=rows,
            store_id=self.store_id,
            connection_id=conn.id if conn else None,
            ad_account_id=acct_id,
            currency=cfg.get("currency_code") or "USD",
            account_timezone=cfg.get("time_zone"),
        )

    def _replace_date_window(
        self,
        metrics: List[AdPerformanceMetric],
        account_id: str,
        start_date: date,
        end_date: date,
    ) -> int:
        existing = self.db.execute(
            select(AdPerformanceMetric).where(
                and_(
                    AdPerformanceMetric.store_id == self.store_id,
                    AdPerformanceMetric.provider == self.provider_name,
                    AdPerformanceMetric.ad_account_id == account_id,
                    AdPerformanceMetric.report_date >= start_date,
                    AdPerformanceMetric.report_date <= end_date,
                )
            )
        ).scalars().all()
        for old in existing:
            self.db.delete(old)
        self.db.flush()
        for m in metrics:
            self.db.add(m)
        return len(metrics)

    def _run_sync(self, start_date: date, end_date: date, incremental: bool) -> SyncResult:
        conn = self.get_connection()
        if not conn or conn.connection_status != "connected":
            return SyncResult(success=False, error_message="Meta Ads is not connected.")
        if not conn.provider_property_id:
            return SyncResult(success=False, error_message="No Meta ad account selected.")

        sync_log = SyncLog(
            store_id=self.store_id,
            sync_type="meta_ads_incremental" if incremental else "meta_ads_sync",
            status="started",
            records_synced=0,
        )
        self.db.add(sync_log)
        self.db.flush()

        try:
            client = self._get_client()
            campaign_rows = client.fetch_campaign_insights(
                ad_account_id=conn.provider_property_id,
                start_date=start_date,
                end_date=end_date,
                level="campaign",
            )
            ad_rows = client.fetch_campaign_insights(
                ad_account_id=conn.provider_property_id,
                start_date=start_date,
                end_date=end_date,
                level="ad",
            )
            raw_rows = campaign_rows + ad_rows
            metrics = self.normalize_data(raw_rows)
            records_count = self._replace_date_window(
                metrics,
                account_id=conn.provider_property_id,
                start_date=start_date,
                end_date=end_date,
            )

            now_utc = datetime.now(timezone.utc)
            conn.last_sync_at = now_utc
            conn.last_sync_error = None
            sync_log.status = "completed"
            sync_log.records_synced = records_count
            sync_log.completed_at = now_utc
            self.db.commit()

            return SyncResult(
                success=True,
                records_synced=records_count,
                details={"ad_account_id": conn.provider_property_id, "incremental": incremental},
            )
        except Exception as exc:
            logger.error("Meta Ads sync failed: %s", exc)
            self.db.rollback()
            now_utc = datetime.now(timezone.utc)
            self._connection = None
            refreshed_conn = self.get_connection()
            if refreshed_conn:
                refreshed_conn.last_sync_error = str(exc)
                if isinstance(exc, MetaAdsAuthError):
                    refreshed_conn.connection_status = (
                        "expired" if "expired" in str(exc).lower() else "error"
                    )
            self.db.add(
                SyncLog(
                    store_id=self.store_id,
                    sync_type="meta_ads_incremental" if incremental else "meta_ads_sync",
                    status="failed",
                    records_synced=0,
                    error_message=str(exc),
                    completed_at=now_utc,
                )
            )
            self.db.commit()
            return SyncResult(success=False, error_message=str(exc))

    def initial_sync(self, date_range: Optional[Tuple[date, date]] = None) -> SyncResult:
        end_d = date_range[1] if date_range else datetime.now(timezone.utc).date()
        start_d = date_range[0] if date_range else (end_d - timedelta(days=30))
        return self._run_sync(start_date=start_d, end_date=end_d, incremental=False)

    def incremental_sync(self, since: Optional[datetime] = None) -> SyncResult:
        end_d = datetime.now(timezone.utc).date()
        if since is not None:
            start_d = (since - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)).date()
        else:
            conn = self.get_connection()
            if conn and conn.last_sync_at:
                start_d = conn.last_sync_at.date() - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)
            else:
                start_d = end_d - timedelta(days=INCREMENTAL_LOOKBACK_DAYS)
        return self._run_sync(start_date=start_d, end_date=end_d, incremental=True)

    def get_sync_status(self) -> Dict[str, Any]:
        conn = self.get_connection()
        if not conn:
            return {
                "is_connected": False,
                "connection_status": "disconnected",
                "provider_property_id": None,
                "provider_property_name": None,
                "currency_code": None,
                "time_zone": None,
                "last_validated_at": None,
                "last_sync_at": None,
                "last_sync_error": None,
                "token_expired": False,
            }
        cfg = conn.config_json if isinstance(conn.config_json, dict) else {}
        now_utc = datetime.now(timezone.utc)
        token_expired = False
        if conn.token_expiry:
            exp = conn.token_expiry if conn.token_expiry.tzinfo else conn.token_expiry.replace(tzinfo=timezone.utc)
            token_expired = exp <= now_utc
        connection_status = "expired" if token_expired else conn.connection_status
        return {
            "is_connected": conn.connection_status == "connected" and not token_expired,
            "connection_status": connection_status,
            "provider_property_id": conn.provider_property_id,
            "provider_property_name": conn.provider_property_name,
            "currency_code": cfg.get("currency_code"),
            "time_zone": cfg.get("time_zone"),
            "last_validated_at": conn.last_validated_at,
            "last_sync_at": conn.last_sync_at,
            "last_sync_error": (
                "Meta access token expired. Reconnect this account to continue syncing."
                if token_expired
                else conn.last_sync_error
            ),
            "token_expired": token_expired,
        }

    def disconnect(self) -> bool:
        conn = self.get_connection()
        if not conn:
            return True
        if conn.encrypted_access_token:
            try:
                revoke_permissions(decrypt_token(conn.encrypted_access_token))
            except Exception:
                pass
        conn.encrypted_access_token = None
        conn.encrypted_refresh_token = None
        conn.token_expiry = None
        conn.connection_status = "disconnected"
        conn.provider_property_id = None
        conn.provider_property_name = None
        conn.last_sync_error = None
        self.db.commit()
        return True
