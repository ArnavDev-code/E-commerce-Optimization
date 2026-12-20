"""PostHog REST & Query API client with SSRF protection, credential checks, and rate-limit handling."""

from __future__ import annotations

import ipaddress
import logging
import socket
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse, urlunsplit

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class PostHogClientError(Exception):
    """Base exception for PostHog API client errors."""


class PostHogAuthError(PostHogClientError):
    """Raised when PostHog API credentials are invalid, wrong token type, or missing scopes."""


class PostHogPermissionError(PostHogAuthError):
    """Raised when PostHog rejects a request because the key lacks permission."""


class PostHogRateLimitError(PostHogClientError):
    """Raised when PostHog API rate limits are exceeded after retries."""


def _is_ip_blocked(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_localhost: bool) -> bool:
    if ip_obj.is_loopback and allow_localhost:
        return False
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def normalize_posthog_endpoint(
    endpoint: str,
    allow_localhost: Optional[bool] = None,
) -> str:
    """Validate and normalize a PostHog Cloud or self-hosted endpoint with SSRF protection."""
    raw = (endpoint or "").strip().rstrip("/")
    if not raw:
        raise PostHogClientError("PostHog endpoint URL is required.")

    parsed = urlparse(raw)
    if parsed.scheme not in ("https", "http") or not parsed.netloc or not parsed.hostname:
        raise PostHogClientError(f"Invalid PostHog endpoint URL: {endpoint}")

    if parsed.username or parsed.password:
        raise PostHogClientError("PostHog endpoint URL must not contain embedded credentials.")

    if allow_localhost is None:
        allow_localhost = bool(get_settings().DEMO_MODE)

    hostname = parsed.hostname.lower()
    is_local_host = hostname in ("localhost", "127.0.0.1", "::1")

    if parsed.scheme == "http":
        if not (is_local_host and allow_localhost):
            raise PostHogClientError(
                "Self-hosted PostHog endpoints must use HTTPS (HTTP is only allowed for localhost in local development)."
            )

    # Reject literal metadata/private IPs and validate DNS resolution
    try:
        ip_literal = ipaddress.ip_address(hostname)
        if _is_ip_blocked(ip_literal, allow_localhost=allow_localhost):
            raise PostHogClientError(
                f"Blocked PostHog endpoint IP address ({hostname}) for SSRF protection."
            )
    except ValueError:
        # Hostname is a domain name; resolve and check all returned IPs
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise PostHogClientError(f"Could not resolve PostHog endpoint hostname: {hostname}") from exc

        if not addr_info:
            raise PostHogClientError(f"No IP addresses resolved for PostHog endpoint: {hostname}")

        for family, _, _, _, sockaddr in addr_info:
            ip_str = sockaddr[0]
            try:
                resolved_ip = ipaddress.ip_address(ip_str)
            except ValueError:
                continue
            if _is_ip_blocked(resolved_ip, allow_localhost=allow_localhost):
                raise PostHogClientError(
                    f"PostHog endpoint {hostname} resolves to a blocked internal/metadata IP ({ip_str})."
                )

    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")


def validate_posthog_key_format(api_key: str) -> str:
    """Ensure the provided credential is a Personal API Key (not a write-only ingestion token)."""
    cleaned = (api_key or "").strip()
    if not cleaned or len(cleaned) < 8:
        raise PostHogAuthError("A valid PostHog Personal API Key is required.")
    if cleaned.startswith("phc_"):
        raise PostHogAuthError(
            "Project Ingestion Tokens (phc_...) are write-only and cannot query analytics. "
            "Please provide a PostHog Personal API Key (phx_...) with project:read and query:read scopes."
        )
    if cleaned.startswith("phs_"):
        raise PostHogAuthError(
            "Project Secret API Keys (phs_...) are not supported for user-scoped project discovery. "
            "Please provide a PostHog Personal API Key (phx_...) with project:read and query:read scopes."
        )
    return cleaned


class PostHogClient:
    """HTTP client for PostHog project discovery and HogQL Query API execution."""

    def __init__(
        self,
        api_key: str,
        endpoint: str = "https://us.posthog.com",
        timeout: float = 15.0,
        max_rate_limit_retries: int = 2,
        allow_localhost: Optional[bool] = None,
    ):
        self.api_key = validate_posthog_key_format(api_key)
        self.endpoint = normalize_posthog_endpoint(endpoint, allow_localhost=allow_localhost)
        self.timeout = httpx.Timeout(connect=5.0, read=timeout, write=5.0, pool=5.0)
        self.max_rate_limit_retries = max_rate_limit_retries

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _log_request_failure(
        method: str,
        url: str,
        error: Exception,
        status_code: Optional[int] = None,
        reason: Optional[str] = None,
    ) -> None:
        logger.warning(
            "PostHog API request failed: method=%s url=%s exception=%s "
            "http_status=%s reason=%s",
            method,
            url,
            type(error).__name__,
            status_code if status_code is not None else "unavailable",
            reason or "unavailable",
        )

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not path.startswith("/"):
            raise PostHogClientError("PostHog API path must be relative to the validated endpoint.")
        url = f"{self.endpoint}{path}"

        attempts = 0
        while True:
            try:
                with httpx.Client(timeout=self.timeout, follow_redirects=False) as client:
                    resp = client.request(
                        method,
                        url,
                        headers=self._headers(),
                        params=params,
                        json=json_body,
                    )
            except httpx.RequestError as exc:
                error = PostHogClientError(
                    f"Failed to connect to PostHog at {self.endpoint}: {exc}"
                )
                self._log_request_failure(method, url, error)
                raise error from exc

            if 300 <= resp.status_code < 400:
                error = PostHogClientError(
                    "PostHog endpoint returned a redirect, which is blocked for security."
                )
                self._log_request_failure(
                    method, url, error, resp.status_code, resp.reason_phrase
                )
                raise error

            if resp.status_code == 401:
                error = PostHogAuthError("Invalid or expired PostHog Personal API Key.")
                self._log_request_failure(
                    method, url, error, resp.status_code, resp.reason_phrase
                )
                raise error

            if resp.status_code == 403:
                error = PostHogPermissionError(
                    "PostHog Personal API Key lacks required permissions. "
                    "Ensure 'project:read' and 'query:read' scopes are enabled."
                )
                self._log_request_failure(
                    method, url, error, resp.status_code, resp.reason_phrase
                )
                raise error

            if resp.status_code == 429:
                if attempts < self.max_rate_limit_retries:
                    retry_after_raw = resp.headers.get("Retry-After", "1")
                    try:
                        delay = min(float(retry_after_raw), 2.0)
                    except ValueError:
                        delay = 1.0
                    attempts += 1
                    logger.warning(
                        "PostHog API rate limit (429). Retrying in %.2fs (attempt %d/%d).",
                        delay,
                        attempts,
                        self.max_rate_limit_retries,
                    )
                    time.sleep(delay)
                    continue
                error = PostHogRateLimitError(
                    "PostHog API rate limit exceeded. Please wait and retry synchronization."
                )
                self._log_request_failure(
                    method, url, error, resp.status_code, resp.reason_phrase
                )
                raise error

            if resp.status_code >= 400:
                detail = resp.text[:300] if resp.text else f"HTTP {resp.status_code}"
                error = PostHogClientError(
                    f"PostHog API error ({resp.status_code}): {detail}"
                )
                self._log_request_failure(
                    method, url, error, resp.status_code, resp.reason_phrase
                )
                raise error

            try:
                data = resp.json()
            except ValueError as exc:
                error = PostHogClientError("Invalid JSON response from PostHog API.")
                self._log_request_failure(
                    method, url, error, resp.status_code, resp.reason_phrase
                )
                raise error from exc

            if not isinstance(data, dict):
                error = PostHogClientError(
                    "Unexpected JSON response from PostHog API: expected an object."
                )
                self._log_request_failure(
                    method, url, error, resp.status_code, resp.reason_phrase
                )
                raise error
            return data

    def list_projects(self) -> List[Dict[str, Any]]:
        """Discover accessible PostHog projects (requires project:read)."""
        endpoint = urlparse(self.endpoint)
        next_path: Optional[str] = "/api/projects/"
        projects: List[Dict[str, Any]] = []
        seen_pages = set()

        for _ in range(1000):
            if not next_path or next_path in seen_pages:
                if next_path:
                    raise PostHogClientError("PostHog project pagination did not advance.")
                return projects
            seen_pages.add(next_path)

            data = self._request("GET", next_path)
            results = data.get("results", [])
            if not isinstance(results, list):
                raise PostHogClientError(
                    "Unexpected PostHog projects response: 'results' must be a list."
                )
            for item in results:
                if not isinstance(item, dict):
                    raise PostHogClientError(
                        "Unexpected PostHog projects response: each project must be an object."
                    )
                project_id = item.get("project_id")
                if project_id is None:
                    project_id = item.get("id")
                if project_id is None:
                    raise PostHogClientError(
                        "Unexpected PostHog projects response: project identifier is missing."
                    )
                org = item.get("organization")
                org_name = org.get("name") if isinstance(org, dict) else None
                projects.append(
                    {
                        "project_id": str(project_id),
                        "name": item.get("name") or f"Project {project_id}",
                        "uuid": item.get("uuid"),
                        "organization_name": org_name,
                    }
                )

            next_url = data.get("next")
            if not next_url:
                return projects
            resolved_next = urlparse(urljoin(f"{self.endpoint}/", str(next_url)))
            if (
                resolved_next.scheme.lower() != endpoint.scheme.lower()
                or resolved_next.netloc.lower() != endpoint.netloc.lower()
            ):
                raise PostHogClientError(
                    "PostHog project pagination returned an unexpected endpoint."
                )
            next_path = urlunsplit(
                ("", "", resolved_next.path, resolved_next.query, "")
            )

        raise PostHogClientError("PostHog project pagination exceeded 1,000 pages.")

    def run_hogql_query(self, project_id: str, query: str) -> Dict[str, Any]:
        """Execute a server-generated HogQL query via PostHog Query API (requires query:read)."""
        return self._request(
            "POST",
            f"/api/projects/{project_id}/query/",
            json_body={
                "query": {
                    "kind": "HogQLQuery",
                    "query": query,
                }
            },
        )

    def test_connection(self, project_id: Optional[str] = None) -> bool:
        """Verify Personal API Key has both project:read and query:read permissions."""
        projects = self.list_projects()
        project_ids = (
            [project_id]
            if project_id
            else [project["project_id"] for project in projects]
        )
        if not project_ids:
            raise PostHogClientError(
                "No accessible PostHog project was returned; cannot verify query:read permission."
            )

        last_permission_error: Optional[PostHogPermissionError] = None
        for target_project in project_ids:
            try:
                self.run_hogql_query(target_project, "SELECT 1")
                return True
            except PostHogPermissionError as exc:
                last_permission_error = exc

        if last_permission_error is None:
            raise PostHogClientError("PostHog query permission could not be verified.")
        raise last_permission_error
