"""Meta Marketing API v27.0 client with pagination and rate-limit handling."""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_META_RATE_LIMIT_CODES = {4, 17, 32, 613, 80004}
_META_AUTH_CODES = {10, 190, 200}


class MetaAdsClientError(Exception):
    """Base exception for Meta Marketing API errors."""


class MetaAdsAuthError(MetaAdsClientError):
    """Raised when Meta OAuth token is expired, invalid, or lacks ads_read."""


class MetaAdsRateLimitError(MetaAdsClientError):
    """Raised when Meta API rate limits are exceeded after retries."""


class MetaAdsClient:
    """Read-only HTTP client for Meta Graph & Marketing API v27.0."""

    def __init__(
        self,
        access_token: str,
        api_version: Optional[str] = None,
        timeout: float = 25.0,
        max_retries: int = 2,
    ):
        self.access_token = access_token
        self.api_version = (api_version or settings.META_API_VERSION or "v27.0").strip()
        self.base_url = f"https://graph.facebook.com/{self.api_version}"
        self.timeout = httpx.Timeout(connect=5.0, read=timeout, write=5.0, pool=5.0)
        self.max_retries = max_retries

    def _request(
        self,
        method: str,
        path_or_url: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        url = (
            path_or_url
            if path_or_url.startswith("https://")
            else f"{self.base_url}{path_or_url}"
        )
        req_params = dict(params or {})
        if not path_or_url.startswith("https://"):
            req_params["access_token"] = self.access_token

        attempts = 0
        while True:
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.request(method, url, params=req_params)
            except httpx.RequestError as exc:
                # Absolute paging URLs may contain a bearer token; never echo request URLs.
                raise MetaAdsClientError("Network error contacting Meta Graph API.") from exc

            try:
                data = resp.json()
            except ValueError as exc:
                if resp.status_code >= 400:
                    raise MetaAdsClientError(f"Meta API error ({resp.status_code})") from exc
                raise MetaAdsClientError("Invalid JSON response from Meta Graph API.") from exc

            err_obj = data.get("error") if isinstance(data, dict) else None
            err_code = err_obj.get("code") if isinstance(err_obj, dict) else None

            if resp.status_code == 429 or err_code in _META_RATE_LIMIT_CODES:
                if attempts < self.max_retries:
                    attempts += 1
                    time.sleep(1.0)
                    continue
                raise MetaAdsRateLimitError("Meta API rate limit exceeded. Please retry later.")

            if resp.status_code in (401, 403) or err_code in _META_AUTH_CODES:
                msg = err_obj.get("message") if isinstance(err_obj, dict) else resp.text[:250]
                raise MetaAdsAuthError(f"Meta authorization failed: {msg}")

            if resp.status_code >= 400 or err_obj:
                msg = err_obj.get("message") if isinstance(err_obj, dict) else resp.text[:250]
                raise MetaAdsClientError(f"Meta API error ({resp.status_code}): {msg}")

            return data if isinstance(data, dict) else {"data": data}

    def discover_ad_accounts(self) -> List[Dict[str, Any]]:
        """Discover accessible Meta Ad Accounts (/me/adaccounts)."""
        accounts: List[Dict[str, Any]] = []
        next_url: Optional[str] = "/me/adaccounts"
        params: Optional[Dict[str, Any]] = {
            "fields": "id,account_id,name,currency,timezone_name,account_status",
            "limit": 100,
        }
        pages = 0
        while next_url and pages < 20:
            payload = self._request("GET", next_url, params=params if pages == 0 else None)
            for item in payload.get("data", []):
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                accounts.append(
                    {
                        "ad_account_id": str(item["id"]),
                        "account_id_numeric": str(item.get("account_id") or ""),
                        "name": item.get("name") or str(item["id"]),
                        "currency": item.get("currency") or "USD",
                        "timezone_name": item.get("timezone_name"),
                        "account_status": item.get("account_status"),
                    }
                )
            paging = payload.get("paging") or {}
            next_url = paging.get("next")
            pages += 1
        if next_url:
            raise MetaAdsClientError(
                "Meta ad-account pagination exceeded the configured limit of 20 pages."
            )
        return accounts

    def fetch_campaign_insights(
        self,
        ad_account_id: str,
        start_date: date,
        end_date: date,
        level: str = "campaign",
        max_pages: int = 30,
    ) -> List[Dict[str, Any]]:
        """Retrieve daily campaign- or ad-level Insights."""
        if level not in ("campaign", "ad"):
            raise ValueError("Meta Insights level must be 'campaign' or 'ad'.")
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        all_rows: List[Dict[str, Any]] = []
        next_url: Optional[str] = f"/{acct}/insights"
        fields = (
            "campaign_id,campaign_name,date_start,date_stop,impressions,reach,clicks,"
            "inline_link_clicks,ctr,cpc,spend,frequency,actions,action_values"
        )
        if level == "ad":
            fields += ",adset_id,adset_name,ad_id"
        params: Optional[Dict[str, Any]] = {
            "level": level,
            "time_increment": 1,
            "time_range": json.dumps(
                {"since": start_date.isoformat(), "until": end_date.isoformat()}
            ),
            "fields": fields,
            "action_attribution_windows": json.dumps(["7d_click"]),
            "limit": 200,
        }
        pages = 0
        while next_url and pages < max_pages:
            payload = self._request("GET", next_url, params=params if pages == 0 else None)
            rows = payload.get("data", [])
            if isinstance(rows, list):
                all_rows.extend(rows)
            paging = payload.get("paging") or {}
            next_url = paging.get("next")
            pages += 1
        if next_url:
            raise MetaAdsClientError(
                f"Meta Insights pagination exceeded the configured limit of {max_pages} pages."
            )
        return all_rows
