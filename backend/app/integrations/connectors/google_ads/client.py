"""Google Ads API v26 REST/GAQL client with pagination and quota/rate-limit handling."""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings
from app.integrations.connectors.google_ads.queries import (
    build_campaign_daily_query,
    build_customer_account_query,
    build_customer_clients_query,
    normalize_customer_id,
)

logger = logging.getLogger(__name__)
settings = get_settings()


class GoogleAdsClientError(Exception):
    """Base error for Google Ads API operations."""

    def __init__(self, message: str, errors: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message)
        self.errors = errors or []


class GoogleAdsAuthError(GoogleAdsClientError):
    """Raised when Google Ads OAuth credentials or account permissions fail."""


class GoogleAdsRateLimitError(GoogleAdsClientError):
    """Raised when Google Ads API quota/rate limits are exceeded after retries."""


class GoogleAdsClient:
    """Read-only HTTP client for Google Ads API (v26 Cloud-project access model)."""

    def __init__(
        self,
        access_token: str,
        api_version: Optional[str] = None,
        login_customer_id: Optional[str] = None,
        timeout: float = 25.0,
        max_retries: int = 2,
    ):
        self.access_token = access_token
        self.api_version = (api_version or settings.GOOGLE_ADS_API_VERSION or "v26").strip()
        self.login_customer_id = normalize_customer_id(login_customer_id) if login_customer_id else None
        self.base_url = f"https://googleads.googleapis.com/{self.api_version}"
        self.timeout = httpx.Timeout(connect=5.0, read=timeout, write=5.0, pool=5.0)
        self.max_retries = max_retries
        self.discovery_errors: List[str] = []

    def _headers(
        self,
        login_customer_id: Optional[str] = None,
        include_configured_login_customer_id: bool = True,
    ) -> Dict[str, str]:
        headers: Dict[str, str] = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        effective_login_cid = login_customer_id
        if effective_login_cid is None and include_configured_login_customer_id:
            effective_login_cid = self.login_customer_id
        if effective_login_cid:
            headers["login-customer-id"] = normalize_customer_id(effective_login_cid)
        developer_token = settings.GOOGLE_ADS_DEVELOPER_TOKEN.strip()
        if developer_token:
            headers["developer-token"] = developer_token
        return headers

    @staticmethod
    def _provider_error(response: httpx.Response) -> tuple[str, List[Dict[str, Any]]]:
        try:
            payload = response.json()
        except ValueError:
            return response.text, []

        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        failures = []
        for detail in error.get("details", []) if isinstance(error, dict) else []:
            if (
                isinstance(detail, dict)
                and isinstance(detail.get("@type"), str)
                and detail["@type"].endswith("GoogleAdsFailure")
            ):
                failures.extend(
                    item for item in detail.get("errors", []) if isinstance(item, dict)
                )

        message = error.get("message") if isinstance(error, dict) else None
        if failures:
            return (
                f"{message or 'Google Ads API request failed.'} "
                f"GoogleAdsFailure errors: {json.dumps(failures, sort_keys=True)}",
                failures,
            )
        return message or response.text, []

    def _request(
        self,
        method: str,
        path: str,
        json_body: Optional[Dict[str, Any]] = None,
        login_customer_id: Optional[str] = None,
        include_login_customer_id: bool = True,
    ) -> Any:
        url = f"{self.base_url}{path}"
        attempts = 0
        while True:
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.request(
                        method,
                        url,
                        headers=self._headers(
                            login_customer_id=login_customer_id,
                            include_configured_login_customer_id=include_login_customer_id,
                        ),
                        json=json_body,
                    )
            except httpx.RequestError as exc:
                raise GoogleAdsClientError(f"Network error contacting Google Ads API: {exc}") from exc

            if resp.status_code == 401:
                message, errors = self._provider_error(resp)
                raise GoogleAdsAuthError(
                    f"Google Ads OAuth token is invalid or expired. {message}",
                    errors=errors,
                )

            if resp.status_code == 403:
                message, errors = self._provider_error(resp)
                raise GoogleAdsAuthError(
                    f"Google Ads account access denied (403): {message}",
                    errors=errors,
                )

            if resp.status_code in (429, 503):
                if attempts < self.max_retries:
                    retry_after = resp.headers.get("Retry-After", "1")
                    try:
                        delay = min(float(retry_after), 2.0)
                    except ValueError:
                        delay = 1.0
                    attempts += 1
                    logger.warning(
                        "Google Ads API throttled (%s). Retrying in %.2fs (%d/%d).",
                        resp.status_code,
                        delay,
                        attempts,
                        self.max_retries,
                    )
                    time.sleep(delay)
                    continue
                raise GoogleAdsRateLimitError(
                    "Google Ads API quota or rate limit exceeded. Please retry later."
                )

            if resp.status_code >= 400:
                message, errors = self._provider_error(resp)
                raise GoogleAdsClientError(
                    f"Google Ads API error ({resp.status_code}): {message}",
                    errors=errors,
                )

            try:
                return resp.json()
            except ValueError as exc:
                raise GoogleAdsClientError("Invalid JSON response from Google Ads API.") from exc

    def list_accessible_customers(self) -> List[str]:
        """Return accessible Google Ads customer IDs via customers:listAccessibleCustomers."""
        data = self._request(
            "GET",
            "/customers:listAccessibleCustomers",
            include_login_customer_id=False,
        )
        resource_names = data.get("resourceNames", []) if isinstance(data, dict) else []
        return [
            normalize_customer_id(rn)
            for rn in resource_names
            if isinstance(rn, str) and rn.strip()
        ]

    def search_gaql(
        self,
        customer_id: str,
        query: str,
        login_customer_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Execute a GAQL query via GoogleAdsService.Search with pageToken pagination."""
        cid = normalize_customer_id(customer_id)
        all_rows: List[Dict[str, Any]] = []
        page_token: Optional[str] = None

        while True:
            body: Dict[str, Any] = {"query": query}
            if page_token:
                body["pageToken"] = page_token
            data = self._request(
                "POST",
                f"/customers/{cid}/googleAds:search",
                json_body=body,
                login_customer_id=login_customer_id,
            )
            # Support both Search ({results, nextPageToken}) and SearchStream ([{results}, ...]) shapes
            if isinstance(data, list):
                for batch in data:
                    if isinstance(batch, dict):
                        all_rows.extend(batch.get("results", []))
                break
            elif isinstance(data, dict):
                all_rows.extend(data.get("results", []))
                page_token = data.get("nextPageToken")
                if not page_token:
                    break
            else:
                break

        return all_rows

    def discover_accounts(self) -> List[Dict[str, Any]]:
        """Discover direct accounts and manager-linked clients without querying client-only resources on non-managers."""
        root_ids = self.list_accessible_customers()
        discovered: Dict[str, Dict[str, Any]] = {}
        self.discovery_errors = []
        for root_cid in root_ids:
            try:
                rows = self.search_gaql(
                    root_cid,
                    build_customer_account_query(),
                    login_customer_id=root_cid,
                )
                customer = (
                    rows[0].get("customer") or rows[0].get("customer_account") or {}
                    if rows
                    else {}
                )
                if not customer:
                    raise GoogleAdsClientError(
                        f"Customer details were not returned for {root_cid}."
                    )

                customer_status = customer.get("status")
                if customer_status and customer_status != "ENABLED":
                    warning = (
                        f"Google Ads discovery skipped customer {root_cid}: "
                        f"account status is {customer_status}."
                    )
                    self.discovery_errors.append(warning)
                    logger.warning("%s", warning)
                    continue

                is_manager = bool(customer.get("manager", False))
                discovered[root_cid] = {
                    "customer_id": normalize_customer_id(
                        str(customer.get("id") or root_cid)
                    ),
                    "descriptive_name": customer.get("descriptiveName")
                    or customer.get("descriptive_name")
                    or f"Account {root_cid}",
                    "currency_code": customer.get("currencyCode")
                    or customer.get("currency_code")
                    or "USD",
                    "time_zone": customer.get("timeZone")
                    or customer.get("time_zone"),
                    "is_manager": is_manager,
                    "login_customer_id": root_cid if is_manager else None,
                }
                if not is_manager:
                    continue

                client_rows = self.search_gaql(
                    root_cid,
                    build_customer_clients_query(),
                    login_customer_id=root_cid,
                )
            except GoogleAdsClientError as exc:
                message = (
                    f"Could not discover Google Ads customer accounts for "
                    f"{root_cid}: {exc}"
                )
                self.discovery_errors.append(message)
                logger.warning(
                    "Google Ads discovery skipped customer %s: %s; provider errors=%s",
                    root_cid,
                    exc,
                    json.dumps(exc.errors, sort_keys=True),
                )
                continue

            for row in client_rows:
                cc = row.get("customerClient") or row.get("customer_client") or {}
                raw_id = cc.get("id") or cc.get("clientCustomer") or root_cid
                try:
                    cid = normalize_customer_id(str(raw_id))
                except ValueError:
                    continue
                is_mgr = bool(cc.get("manager", False))
                login_cid = root_cid if cid != root_cid else None
                # Prefer direct or manager-scoped entry for non-manager client accounts
                if cid not in discovered or (login_cid and not discovered[cid].get("login_customer_id")):
                    discovered[cid] = {
                        "customer_id": cid,
                        "descriptive_name": cc.get("descriptiveName") or cc.get("descriptive_name") or f"Account {cid}",
                        "currency_code": cc.get("currencyCode") or cc.get("currency_code") or "USD",
                        "time_zone": cc.get("timeZone") or cc.get("time_zone"),
                        "is_manager": is_mgr,
                        "login_customer_id": login_cid,
                    }

        return list(discovered.values())

    def fetch_campaign_metrics(
        self,
        customer_id: str,
        start_date: date,
        end_date: date,
        login_customer_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch daily campaign performance rows via GAQL."""
        query = build_campaign_daily_query(start_date, end_date)
        return self.search_gaql(
            customer_id=customer_id,
            query=query,
            login_customer_id=login_customer_id,
        )
