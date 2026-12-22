"""Meta Marketing API v27.0 OAuth 2.0 helpers (read-only scope: ads_read)."""

from __future__ import annotations

import logging
import urllib.parse
from typing import Any, Dict

import httpx

from app.config import get_settings
from app.integrations.oauth_config import validate_oauth_redirect_uri

logger = logging.getLogger(__name__)
settings = get_settings()


class MetaOAuthError(Exception):
    """Raised when Meta OAuth operations fail."""


def _get_app_credentials() -> tuple[str, str]:
    app_id = settings.META_APP_ID.strip()
    app_secret = settings.META_APP_SECRET.strip()
    missing = []
    if not app_id:
        missing.append("META_APP_ID")
    if not app_secret:
        missing.append("META_APP_SECRET")
    if missing:
        raise MetaOAuthError(f"{', '.join(missing)} is not configured on the server.")
    return app_id, app_secret


def _get_redirect_uri() -> str:
    try:
        return validate_oauth_redirect_uri(
            env_name="META_REDIRECT_URI",
            redirect_uri=settings.META_REDIRECT_URI,
            callback_path="/api/integrations/meta-ads/callback",
            app_env=settings.APP_ENV,
        )
    except ValueError as exc:
        raise MetaOAuthError(str(exc)) from exc


def build_meta_auth_url(state: str) -> str:
    """Construct Meta OAuth dialog URL requesting only read-only ads_read scope."""
    app_id, _ = _get_app_credentials()
    version = (settings.META_API_VERSION or "v27.0").strip()
    params = {
        "client_id": app_id,
        "redirect_uri": _get_redirect_uri(),
        "state": state,
        "scope": "ads_read",
        "response_type": "code",
    }
    return f"https://www.facebook.com/{version}/dialog/oauth?{urllib.parse.urlencode(params)}"


def exchange_code_for_token(code: str) -> Dict[str, Any]:
    """Exchange OAuth code for short-lived token, then upgrade to long-lived token when supported."""
    app_id, app_secret = _get_app_credentials()
    redirect_uri = _get_redirect_uri()
    version = (settings.META_API_VERSION or "v27.0").strip()
    token_url = f"https://graph.facebook.com/{version}/oauth/access_token"
    params = {
        "client_id": app_id,
        "client_secret": app_secret,
        "redirect_uri": redirect_uri,
        "code": code,
    }
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(token_url, params=params)
            if resp.status_code != 200:
                raise MetaOAuthError(
                    f"Meta token exchange failed ({resp.status_code})."
                )
            short_data = resp.json()
            short_token = short_data.get("access_token")
            if not short_token:
                raise MetaOAuthError("Meta token response missing access_token.")

            # Attempt upgrade to 60-day long-lived user token
            ll_resp = client.get(
                token_url,
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": app_id,
                    "client_secret": app_secret,
                    "fb_exchange_token": short_token,
                },
            )
            if ll_resp.status_code == 200:
                ll_data = ll_resp.json()
                if ll_data.get("access_token"):
                    return ll_data
            return short_data
    except httpx.RequestError as exc:
        raise MetaOAuthError("Network error during Meta token exchange.") from exc


def revoke_permissions(access_token: str) -> bool:
    """Revoke app permissions on Meta Graph API."""
    version = (settings.META_API_VERSION or "v27.0").strip()
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.delete(
                f"https://graph.facebook.com/{version}/me/permissions",
                params={"access_token": access_token},
            )
            return resp.status_code in (200, 400)
    except httpx.RequestError as exc:
        logger.warning("Failed to revoke Meta permissions: %s", exc)
        return False
