"""Google Ads OAuth 2.0 helpers (scope: https://www.googleapis.com/auth/adwords)."""

from __future__ import annotations

import logging
import urllib.parse
from typing import Any, Dict

import httpx

from app.config import get_settings
from app.integrations.oauth_config import validate_oauth_redirect_uri

logger = logging.getLogger(__name__)
settings = get_settings()

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"


class GoogleAdsOAuthError(Exception):
    """Raised when Google Ads OAuth operations fail."""


def _get_client_credentials() -> tuple[str, str]:
    client_id = settings.GOOGLE_ADS_CLIENT_ID.strip()
    client_secret = settings.GOOGLE_ADS_CLIENT_SECRET.strip()
    missing = []
    if not client_id:
        missing.append("GOOGLE_ADS_CLIENT_ID (or GOOGLE_CLIENT_ID)")
    if not client_secret:
        missing.append("GOOGLE_ADS_CLIENT_SECRET (or GOOGLE_CLIENT_SECRET)")
    if missing:
        raise GoogleAdsOAuthError(
            f"{', '.join(missing)} is not configured on the server."
        )
    return client_id, client_secret


def _get_redirect_uri() -> str:
    try:
        return validate_oauth_redirect_uri(
            env_name="GOOGLE_ADS_REDIRECT_URI",
            redirect_uri=settings.GOOGLE_ADS_REDIRECT_URI,
            callback_path="/api/integrations/google-ads/callback",
            app_env=settings.APP_ENV,
        )
    except ValueError as exc:
        raise GoogleAdsOAuthError(str(exc)) from exc


def build_google_ads_auth_url(state: str) -> str:
    """Construct Google OAuth 2.0 authorization URL with read-only Google Ads scope."""
    client_id, _ = _get_client_credentials()
    params = {
        "client_id": client_id,
        "redirect_uri": _get_redirect_uri(),
        "response_type": "code",
        "scope": settings.GOOGLE_ADS_OAUTH_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{GOOGLE_AUTH_ENDPOINT}?{urllib.parse.urlencode(params)}"


def exchange_code_for_tokens(code: str) -> Dict[str, Any]:
    """Exchange authorization code for Google Ads OAuth access and refresh tokens."""
    client_id, client_secret = _get_client_credentials()
    payload = {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": _get_redirect_uri(),
        "grant_type": "authorization_code",
    }
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(GOOGLE_TOKEN_ENDPOINT, data=payload)
            if resp.status_code != 200:
                raise GoogleAdsOAuthError(
                    f"Google token exchange failed ({resp.status_code})."
                )
            data = resp.json()
            if "access_token" not in data:
                raise GoogleAdsOAuthError("Google token response missing access_token.")
            return data
    except httpx.RequestError as exc:
        raise GoogleAdsOAuthError("Network error during Google Ads token exchange.") from exc


def refresh_access_token(refresh_token: str) -> Dict[str, Any]:
    """Refresh an expired Google Ads OAuth access token."""
    client_id, client_secret = _get_client_credentials()
    payload = {
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
        "grant_type": "refresh_token",
    }
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(GOOGLE_TOKEN_ENDPOINT, data=payload)
            if resp.status_code != 200:
                raise GoogleAdsOAuthError(
                    f"Google Ads token refresh failed ({resp.status_code})."
                )
            data = resp.json()
            if "access_token" not in data:
                raise GoogleAdsOAuthError("Google refresh response missing access_token.")
            return data
    except httpx.RequestError as exc:
        raise GoogleAdsOAuthError("Network error refreshing Google Ads token.") from exc


def revoke_token(token: str) -> bool:
    """Revoke a Google Ads OAuth token at Google's revocation endpoint."""
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(
                GOOGLE_REVOKE_ENDPOINT,
                params={"token": token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            return resp.status_code in (200, 400)
    except httpx.RequestError as exc:
        logger.warning("Failed to reach Google revocation endpoint: %s", exc)
        return False
