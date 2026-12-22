"""Mixpanel Query API client.

Authenticates with a read-only Service Account (HTTP Basic) and queries one project.
The host is chosen from a fixed list of Mixpanel data-residency regions, never from
free text, so a merchant cannot point the server at an internal address.
"""

from __future__ import annotations

import logging
import time
from datetime import date
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

REGION_HOSTS: Dict[str, str] = {
    "us": "https://mixpanel.com",
    "eu": "https://eu.mixpanel.com",
    "in": "https://in.mixpanel.com",
}


class MixpanelClientError(Exception):
    """Base exception for Mixpanel API client errors."""


class MixpanelAuthError(MixpanelClientError):
    """Raised when the Service Account credentials are wrong or lack project access."""


class MixpanelRateLimitError(MixpanelClientError):
    """Raised when the Query API rate limit is still exceeded after retries."""


def base_url_for_region(region: Optional[str]) -> str:
    key = (region or "us").strip().lower()
    if key not in REGION_HOSTS:
        raise MixpanelClientError("Mixpanel region must be one of: us, eu, in.")
    return REGION_HOSTS[key]


def region_for_base_url(url: Optional[str]) -> str:
    for region, host in REGION_HOSTS.items():
        if url and url.rstrip("/") == host:
            return region
    return "us"


def validate_project_id(project_id: str) -> str:
    cleaned = (project_id or "").strip()
    if not cleaned.isdigit():
        raise MixpanelClientError("Mixpanel project ID must contain only digits.")
    return cleaned


class MixpanelClient:
    """Small Query API wrapper: event names and per-day event counts."""

    def __init__(
        self,
        username: str,
        secret: str,
        project_id: str,
        region: str = "us",
        timeout: float = 20.0,
        max_rate_limit_retries: int = 1,
    ):
        self.username = (username or "").strip()
        self.secret = (secret or "").strip()
        if not self.username or not self.secret:
            raise MixpanelAuthError("A Mixpanel Service Account username and secret are required.")
        self.project_id = validate_project_id(project_id)
        self.base_url = base_url_for_region(region)
        self.timeout = httpx.Timeout(connect=5.0, read=timeout, write=5.0, pool=5.0)
        self.max_rate_limit_retries = max_rate_limit_retries

    def _get(self, path: str, params: Dict[str, Any]) -> Any:
        url = f"{self.base_url}{path}"
        query = {**params, "project_id": self.project_id}
        attempts = 0
        while True:
            try:
                with httpx.Client(timeout=self.timeout, follow_redirects=False) as client:
                    resp = client.get(url, params=query, auth=(self.username, self.secret))
            except httpx.RequestError as exc:
                raise MixpanelClientError(f"Failed to connect to Mixpanel: {exc}") from exc

            if 300 <= resp.status_code < 400:
                raise MixpanelClientError("Mixpanel returned a redirect, which is blocked for security.")
            if resp.status_code == 401:
                raise MixpanelAuthError("Invalid Mixpanel Service Account username or secret.")
            if resp.status_code == 403:
                raise MixpanelAuthError(
                    "This Service Account cannot read the project. Give it the Analyst role "
                    "(or higher) on this project, and check the project ID and region."
                )
            if resp.status_code == 429:
                if attempts < self.max_rate_limit_retries:
                    attempts += 1
                    time.sleep(min(_retry_after(resp), 5.0))
                    continue
                raise MixpanelRateLimitError(
                    "Mixpanel Query API rate limit reached (about 60 queries per hour). "
                    "Wait a while and sync again."
                )
            if resp.status_code >= 400:
                raise MixpanelClientError(f"Mixpanel API error ({resp.status_code}): {_error_text(resp)}")
            try:
                return resp.json()
            except ValueError as exc:
                raise MixpanelClientError("Invalid JSON response from Mixpanel.") from exc

    def event_names(self, limit: int = 255) -> List[str]:
        """Names of the project's most active events (also proves the credentials work)."""
        data = self._get("/api/query/events/names", {"type": "general", "limit": limit})
        if not isinstance(data, list):
            raise MixpanelClientError("Unexpected Mixpanel response for event names.")
        return [str(name) for name in data if isinstance(name, str)]

    def test_connection(self) -> bool:
        self.event_names(limit=1)
        return True

    def daily_counts(
        self,
        event: str,
        start_date: date,
        end_date: date,
        segment_property: Optional[str] = None,
        segment_limit: int = 25,
    ) -> Dict[str, Dict[date, int]]:
        """Per-day totals of one event: ``{segment: {date: count}}``.

        Without ``segment_property`` the only segment is the event's own name.
        """
        params: Dict[str, Any] = {
            "event": event,
            "from_date": start_date.isoformat(),
            "to_date": end_date.isoformat(),
            "unit": "day",
            "type": "general",
        }
        if segment_property:
            params["on"] = f'properties["{segment_property}"]'
            params["limit"] = segment_limit
        data = self._get("/api/query/segmentation", params)
        values = ((data or {}).get("data") or {}).get("values") if isinstance(data, dict) else None
        if not isinstance(values, dict):
            raise MixpanelClientError("Unexpected Mixpanel segmentation response.")

        out: Dict[str, Dict[date, int]] = {}
        for segment, per_day in values.items():
            if not isinstance(per_day, dict):
                continue
            days: Dict[date, int] = {}
            for day_str, count in per_day.items():
                try:
                    days[date.fromisoformat(str(day_str)[:10])] = int(count or 0)
                except (TypeError, ValueError):
                    continue
            out[str(segment)] = days
        return out


def _retry_after(resp: httpx.Response) -> float:
    try:
        return float(resp.headers.get("Retry-After", "2"))
    except ValueError:
        return 2.0


def _error_text(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict) and body.get("error"):
            return str(body["error"])[:300]
    except ValueError:
        pass
    return (resp.text or f"HTTP {resp.status_code}")[:300]
