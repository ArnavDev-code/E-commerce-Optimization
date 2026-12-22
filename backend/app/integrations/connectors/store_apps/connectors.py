"""Read-only connectors for apps Shopify merchants commonly install.

Each sync stores a small aggregate snapshot on the connection:
``{"store": {...}, "products": {product_id: {...}}, "findings": [...], "as_of": date}``.
Only counts, rates and fixed labels are kept: no customer or message content.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.base import BaseConnector, SyncResult
from app.models.connection import DataSourceConnection
from app.models.product import Product
from app.models.store import ConnectedStore
from app.utils.security import decrypt_token, encrypt_token

# Judge.me takes its token in the query string; httpx logs full URLs at INFO.
logging.getLogger("httpx").setLevel(logging.WARNING)

KLAVIYO_REVISION = "2026-10-15"
MAX_PAGES = 50


class StoreAppError(Exception):
    """A provider request failed. The message is safe to show the merchant."""


class StoreAppConnector(BaseConnector):
    supported_auth_types: Tuple[str, ...] = ("api_key",)

    def __init__(self, db: Session, store_id: uuid.UUID,
                 connection: Optional[DataSourceConnection] = None):
        self.db = db
        self.store_id = store_id
        self._connection = connection

    def get_connection(self) -> Optional[DataSourceConnection]:
        if not self._connection:
            self._connection = self.db.execute(select(DataSourceConnection).where(
                DataSourceConnection.store_id == self.store_id,
                DataSourceConnection.provider == self.provider_name,
            )).scalar_one_or_none()
        return self._connection

    def _get(self, url: str, **kwargs: Any) -> Any:
        try:
            with httpx.Client(timeout=25.0) as client:
                response = client.get(url, **kwargs)
        except httpx.RequestError as exc:
            raise StoreAppError(f"Could not reach {self.display_name}.") from exc
        if response.status_code in (401, 403):
            raise StoreAppError(f"{self.display_name} rejected the key. Check it and try again.")
        if response.status_code == 429:
            raise StoreAppError(f"{self.display_name} rate limit reached. Try again later.")
        if response.status_code >= 400:
            raise StoreAppError(f"{self.display_name} returned an error ({response.status_code}).")
        try:
            return response.json()
        except ValueError as exc:
            raise StoreAppError(f"{self.display_name} returned an unreadable response.") from exc

    def _products(self) -> List[Product]:
        return list(self.db.execute(
            select(Product).where(Product.store_id == self.store_id)).scalars())

    def fetch_snapshot(self, key: str) -> Dict[str, Any]:
        raise NotImplementedError

    def connect(self, key: str) -> SyncResult:
        """Verify the key by reading data with it, then save both."""
        try:
            snapshot = self.fetch_snapshot(key)
        except StoreAppError as exc:
            return SyncResult(success=False, error_message=str(exc))
        conn = self.get_connection()
        if not conn:
            conn = DataSourceConnection(store_id=self.store_id, provider=self.provider_name)
            self.db.add(conn)
            self._connection = conn
        conn.auth_type = "api_key"
        conn.encrypted_access_token = encrypt_token(key)
        conn.connection_status = "connected"
        self._save(conn, snapshot)
        return SyncResult(success=True, records_synced=len(snapshot["products"]))

    def _save(self, conn: DataSourceConnection, snapshot: Dict[str, Any]) -> None:
        now = datetime.now(timezone.utc)
        conn.config_json = {"snapshot": {**snapshot, "as_of": now.date().isoformat()}}
        conn.last_sync_at = conn.last_validated_at = now
        conn.last_sync_error = None
        self.db.commit()

    def _sync(self) -> SyncResult:
        conn = self.get_connection()
        if not conn or not conn.encrypted_access_token:
            return SyncResult(success=False, error_message=f"{self.display_name} is not connected.")
        try:
            snapshot = self.fetch_snapshot(decrypt_token(conn.encrypted_access_token))
        except StoreAppError as exc:
            conn.last_sync_error = str(exc)
            self.db.commit()
            return SyncResult(success=False, error_message=str(exc))
        self._save(conn, snapshot)
        return SyncResult(success=True, records_synced=len(snapshot["products"]))

    def initial_sync(self, date_range: Optional[Tuple[date, date]] = None) -> SyncResult:
        return self._sync()

    def incremental_sync(self, since: Optional[datetime] = None) -> SyncResult:
        return self._sync()

    def test_connection(self) -> bool:
        return self._sync().success

    def discover_resources(self) -> List[Dict[str, Any]]:
        return []

    def normalize_data(self, raw_data: Any) -> List[Any]:
        return []

    def get_sync_status(self) -> Dict[str, Any]:
        conn = self.get_connection()
        connected = bool(conn and conn.connection_status == "connected")
        snapshot = (conn.config_json or {}).get("snapshot", {}) if connected else {}
        return {
            "provider": self.provider_name,
            "name": self.display_name,
            "is_connected": connected,
            "last_sync_at": conn.last_sync_at if connected else None,
            "last_sync_error": conn.last_sync_error if connected else None,
            "findings": snapshot.get("findings", []),
        }

    def disconnect(self) -> bool:
        conn = self.get_connection()
        if conn:
            conn.encrypted_access_token = None
            conn.config_json = None
            conn.connection_status = "disconnected"
            conn.last_sync_error = None
            self.db.commit()
        return True


class KlaviyoConnector(StoreAppConnector):
    """Which lifecycle email flows are live."""

    provider_name = "klaviyo"
    display_name = "Klaviyo"
    FLOWS = {
        "abandoned cart or checkout": r"abandon\w*.*(cart|checkout)|(cart|checkout).*abandon",
        "browse abandonment": r"browse",
        "welcome": r"welcome",
        "post-purchase": r"post.?purchase|thank.?you|order follow",
        "win-back": r"win.?back|re.?engage",
    }

    def fetch_snapshot(self, key: str) -> Dict[str, Any]:
        headers = {"Authorization": f"Klaviyo-API-Key {key}", "revision": KLAVIYO_REVISION,
                   "accept": "application/vnd.api+json"}
        url: Optional[str] = "https://a.klaviyo.com/api/flows"
        live: List[str] = []
        for _ in range(MAX_PAGES):
            if not url:
                break
            # Never send the key to a host a response points at.
            if urlsplit(url).hostname != "a.klaviyo.com":
                raise StoreAppError("Klaviyo returned an unexpected page link.")
            payload = self._get(url, headers=headers)
            for flow in payload.get("data", []):
                attributes = flow.get("attributes", {})
                if attributes.get("status") == "live" and not attributes.get("archived"):
                    live.append(str(attributes.get("name", "")))
            url = (payload.get("links") or {}).get("next")

        store: Dict[str, str] = {"live_email_flows": str(len(live))}
        findings: List[str] = []
        for label, pattern in self.FLOWS.items():
            found = any(re.search(pattern, name, re.IGNORECASE) for name in live)
            store[f"{label} flow"] = "live" if found else "no live flow with a matching name"
            if not found:
                findings.append(f"No live {label} email flow found (matched by flow name).")
        return {"store": store, "products": {}, "findings": findings}


class JudgeMeConnector(StoreAppConnector):
    """Review count and rating per product."""

    provider_name = "judgeme"
    display_name = "Judge.me"

    def fetch_snapshot(self, key: str) -> Dict[str, Any]:
        store_row = self.db.get(ConnectedStore, self.store_id)
        domain = store_row.shop_domain if store_row else ""
        if not domain.endswith(".myshopify.com"):
            raise StoreAppError("Connect your Shopify store before Judge.me.")

        ratings: Dict[str, List[int]] = {}
        complete = False
        for page in range(1, MAX_PAGES + 1):
            payload = self._get("https://judge.me/api/v1/reviews", params={
                "api_token": key, "shop_domain": domain, "per_page": 100, "page": page})
            reviews = payload.get("reviews", [])
            for review in reviews:
                if review.get("hidden") or not isinstance(review.get("rating"), int):
                    continue
                ratings.setdefault(str(review.get("product_external_id")), []).append(review["rating"])
            if len(reviews) < 100:
                complete = True
                break

        def summary(values: List[int]) -> Dict[str, str]:
            return {
                "review_count": str(len(values)),
                "average_rating": f"{sum(values) / len(values):.1f} of 5",
                "one_or_two_star_reviews": str(sum(1 for value in values if value <= 2)),
            }

        products: Dict[str, Dict[str, str]] = {}
        unreviewed = 0
        low: List[str] = []
        for product in self._products():
            values = ratings.get((product.shopify_product_id or "").rsplit("/", 1)[-1])
            if values:
                products[str(product.id)] = summary(values)
                if len(values) >= 3 and sum(values) / len(values) < 4:
                    low.append(f"{product.title} averages {sum(values) / len(values):.1f} of 5 "
                               f"from {len(values)} reviews.")
            elif complete:
                products[str(product.id)] = {"review_count": "0"}
                unreviewed += 1

        every = [rating for values in ratings.values() for rating in values]
        findings = low[:5]
        if unreviewed:
            findings.append(f"{unreviewed} products have no reviews.")
        if not complete:
            findings.append("Only the latest 5,000 reviews were read.")
        return {"store": summary(every) if every else {}, "products": products, "findings": findings}


class ClarityConnector(StoreAppConnector):
    """Frustration signals per product page. The API only covers the last 3 days."""

    provider_name = "clarity"
    display_name = "Microsoft Clarity"
    SIGNALS = {
        "rageclickcount": "sessions_with_rage_clicks_pct",
        "deadclickcount": "sessions_with_dead_clicks_pct",
        "quickbackclick": "sessions_with_quick_backs_pct",
        "scrolldepth": "average_scroll_depth_pct",
    }

    def fetch_snapshot(self, key: str) -> Dict[str, Any]:
        payload = self._get(
            "https://www.clarity.ms/export-data/api/v1/project-live-insights",
            params={"numOfDays": 3, "dimension1": "URL"},
            headers={"Authorization": f"Bearer {key}"},
        )
        if not isinstance(payload, list):
            raise StoreAppError("Microsoft Clarity returned an unexpected response.")

        by_handle = {product.handle: product for product in self._products() if product.handle}
        sessions: Dict[str, float] = {}
        values: Dict[Tuple[str, str], List[Tuple[str, float]]] = {}
        for metric in payload:
            name = re.sub(r"[^a-z]", "", str(metric.get("metricName", "")).lower())
            for row in metric.get("information") or []:
                url = str(next((v for k, v in row.items() if k.lower() == "url"), "") or "")
                match = re.search(r"/products/([^/?#]+)", url)
                handle = unquote(match.group(1)) if match else None
                if handle not in by_handle:
                    continue
                if name == "traffic":
                    sessions[url] = sessions.get(url, 0) + _number(row.get("totalSessionCount"))
                elif name in self.SIGNALS:
                    field = "averageScrollDepth" if name == "scrolldepth" else "sessionsWithMetricPercentage"
                    if row.get(field) is not None:
                        values.setdefault((handle, self.SIGNALS[name]), []).append(
                            (url, _number(row[field])))

        # One product can have several URLs: weight each by its sessions.
        products: Dict[str, Dict[str, str]] = {}
        findings: List[str] = []
        for (handle, label), pairs in sorted(values.items()):
            weights = [sessions.get(url, 0) for url, _ in pairs]
            if not sum(weights):
                continue
            value = sum(w * v for w, (_, v) in zip(weights, pairs)) / sum(weights)
            product = by_handle[handle]
            entry = products.setdefault(str(product.id), {})
            entry[label] = f"{value:.1f}%"
            entry["sessions_last_3_days"] = str(int(sum(weights)))
            if label == "sessions_with_rage_clicks_pct" and value >= 5 and sum(weights) >= 20:
                findings.append(f"{product.title}: rage clicks in {value:.0f}% of sessions.")
        if not products:
            findings.append("Clarity returned no product-page data for the last 3 days.")
        return {"store": {}, "products": products, "findings": findings[:5]}


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


STORE_APPS: Dict[str, type[StoreAppConnector]] = {
    connector.provider_name: connector
    for connector in (KlaviyoConnector, JudgeMeConnector, ClarityConnector)
}
