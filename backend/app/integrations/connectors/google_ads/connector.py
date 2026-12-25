"""Google Ads connector implementing BaseConnector."""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.integrations.base import BaseConnector, SyncResult
from app.integrations.connectors.google_ads.client import (
    GoogleAdsAuthError,
    GoogleAdsClient,
    GoogleAdsClientError,
    GoogleAdsRateLimitError,
)
from app.integrations.connectors.google_ads.normalizer import normalize_google_ads_rows
from app.integrations.connectors.google_ads.oauth import (
    refresh_access_token,
    revoke_token,
)
from app.models.ads import AdPerformanceMetric
from app.models.connection import DataSourceConnection
from app.models.sync import SyncLog
from app.utils.security import decrypt_token, encrypt_token

logger = logging.getLogger(__name__)

INCREMENTAL_LOOKBACK_DAYS = 3


class GoogleAdsConnector(BaseConnector):
    """Read-only Google Ads connector using OAuth 2.0 and GAQL."""

    provider_name: str = "google_ads"
    display_name: str = "Google Ads"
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
        self.discovery_warnings: List[str] = []

    def get_connection(self) -> Optional[DataSourceConnection]:
        if not self._connection:
            stmt = select(DataSourceConnection).where(
                DataSourceConnection.store_id == self.store_id,
                DataSourceConnection.provider == self.provider_name,
            )
            self._connection = self.db.execute(stmt).scalar_one_or_none()
        return self._connection

    def _get_valid_access_token(self) -> str:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            raise GoogleAdsAuthError("Google Ads is not connected for this store.")

        now_utc = datetime.now(timezone.utc)
        needs_refresh = False
        if conn.token_expiry:
            expiry = conn.token_expiry
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= now_utc + timedelta(minutes=5):
                needs_refresh = True

        if needs_refresh:
            if not conn.encrypted_refresh_token:
                conn.connection_status = "expired"
                conn.last_sync_error = (
                    "Google Ads access token expired and no refresh token is available. Please reconnect."
                )
                self.db.commit()
                raise GoogleAdsAuthError(conn.last_sync_error)
            try:
                refresh_plain = decrypt_token(conn.encrypted_refresh_token)
                tokens = refresh_access_token(refresh_plain)
                new_token = tokens["access_token"]
                expires_in = int(tokens.get("expires_in", 3600))
                conn.encrypted_access_token = encrypt_token(new_token)
                conn.token_expiry = now_utc + timedelta(seconds=expires_in)
                conn.connection_status = "connected"
                self.db.commit()
                return new_token
            except Exception as exc:
                conn.connection_status = "expired"
                conn.last_sync_error = f"Token refresh failed: {exc}"
                self.db.commit()
                raise GoogleAdsAuthError(f"Google Ads authentication expired: {exc}") from exc

        return decrypt_token(conn.encrypted_access_token)

    def _get_client(self) -> GoogleAdsClient:
        conn = self.get_connection()
        token = self._get_valid_access_token()
        cfg = conn.config_json if conn and isinstance(conn.config_json, dict) else {}
        return GoogleAdsClient(
            access_token=token,
            login_customer_id=cfg.get("login_customer_id"),
        )

    def test_connection(self) -> bool:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            return False
        try:
            client = self._get_client()
            client.list_accessible_customers()
            conn.last_validated_at = datetime.now(timezone.utc)
            conn.connection_status = "connected"
            self.db.commit()
            return True
        except GoogleAdsAuthError as exc:
            conn.connection_status = "error"
            conn.last_sync_error = str(exc)
            self.db.commit()
            return False
        except GoogleAdsClientError as exc:
            logger.warning("Google Ads test_connection failed: %s", exc)
            conn.connection_status = "error"
            conn.last_sync_error = str(exc)
            self.db.commit()
            return False

    def discover_resources(self) -> List[Dict[str, Any]]:
        client = self._get_client()
        accounts = client.discover_accounts()
        self.discovery_warnings = client.discovery_errors
        if not accounts and self.discovery_warnings:
            raise GoogleAdsClientError(
                "No accessible Google Ads accounts could be discovered. "
                + " | ".join(self.discovery_warnings)
            )
        return accounts

    def normalize_data(self, raw_data: Any) -> List[AdPerformanceMetric]:
        conn = self.get_connection()
        account_id = conn.provider_property_id if conn and conn.provider_property_id else ""
        rows = raw_data if isinstance(raw_data, list) else []
        return normalize_google_ads_rows(
            rows=rows,
            store_id=self.store_id,
            connection_id=conn.id if conn else None,
            ad_account_id=account_id,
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
            return SyncResult(success=False, error_message="Google Ads is not connected.")
        if not conn.provider_property_id:
            return SyncResult(success=False, error_message="No Google Ads customer account selected.")

        sync_type = "google_ads_incremental" if incremental else "google_ads_sync"
        started_at = datetime.now(timezone.utc)
        sync_log = SyncLog(
            store_id=self.store_id,
            sync_type=sync_type,
            status="started",
            records_synced=0,
            started_at=started_at,
        )
        self.db.add(sync_log)
        self.db.flush()

        try:
            client = self._get_client()
            cfg = dict(conn.config_json or {})
            raw_rows = client.fetch_campaign_metrics(
                customer_id=conn.provider_property_id,
                start_date=start_date,
                end_date=end_date,
                login_customer_id=cfg.get("login_customer_id"),
            )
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
                details={"customer_id": conn.provider_property_id, "incremental": incremental},
            )
        except Exception as exc:
            logger.error("Google Ads sync failed: %s", exc)
            self.db.rollback()
            now_utc = datetime.now(timezone.utc)
            self._connection = None
            refreshed_conn = self.get_connection()
            if refreshed_conn:
                refreshed_conn.last_sync_error = str(exc)
                if isinstance(exc, GoogleAdsAuthError):
                    refreshed_conn.connection_status = (
                        "expired" if "expired" in str(exc).lower() else "error"
                    )
            self.db.add(
                SyncLog(
                    store_id=self.store_id,
                    sync_type=sync_type,
                    status="failed",
                    records_synced=0,
                    error_message=str(exc),
                    started_at=started_at,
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
                "login_customer_id": None,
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
            token_expired = exp <= now_utc and not conn.encrypted_refresh_token
        return {
            "is_connected": conn.connection_status == "connected" and not token_expired,
            "connection_status": "expired" if token_expired else conn.connection_status,
            "provider_property_id": conn.provider_property_id,
            "provider_property_name": conn.provider_property_name,
            "login_customer_id": cfg.get("login_customer_id"),
            "currency_code": cfg.get("currency_code"),
            "time_zone": cfg.get("time_zone"),
            "last_validated_at": conn.last_validated_at,
            "last_sync_at": conn.last_sync_at,
            "last_sync_error": (
                "Google Ads access token expired. Please reconnect."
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
                revoke_token(decrypt_token(conn.encrypted_access_token))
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
