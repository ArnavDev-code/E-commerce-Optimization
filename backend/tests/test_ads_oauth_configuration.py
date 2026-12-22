from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.google_ads import initiate_google_ads_oauth
from app.api.meta_ads import initiate_meta_ads_oauth
from app.config import Settings
from app.integrations.connectors.google_ads import oauth as google_oauth
from app.integrations.connectors.google_ads.oauth import (
    GoogleAdsOAuthError,
    build_google_ads_auth_url,
)
from app.integrations.connectors.meta_ads import oauth as meta_oauth
from app.integrations.connectors.meta_ads.oauth import (
    MetaOAuthError,
    build_meta_auth_url,
)


GOOGLE_CALLBACK = "http://localhost:8000/api/integrations/google-ads/callback"
META_CALLBACK = "http://localhost:8000/api/integrations/meta-ads/callback"


def _configure_google(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_oauth.settings, "APP_ENV", "development")
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_ADS_CLIENT_ID", "google-client-id")
    monkeypatch.setattr(
        google_oauth.settings, "GOOGLE_ADS_CLIENT_SECRET", "google-client-secret"
    )
    monkeypatch.setattr(google_oauth.settings, "GOOGLE_ADS_REDIRECT_URI", GOOGLE_CALLBACK)


def _configure_meta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(meta_oauth.settings, "APP_ENV", "development")
    monkeypatch.setattr(meta_oauth.settings, "META_APP_ID", "meta-app-id")
    monkeypatch.setattr(meta_oauth.settings, "META_APP_SECRET", "meta-app-secret")
    monkeypatch.setattr(meta_oauth.settings, "META_REDIRECT_URI", META_CALLBACK)


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("GOOGLE_ADS_CLIENT_ID", "GOOGLE_ADS_CLIENT_ID"),
        ("GOOGLE_ADS_CLIENT_SECRET", "GOOGLE_ADS_CLIENT_SECRET"),
    ],
)
def test_google_ads_auth_url_reports_each_missing_credential(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    message: str,
) -> None:
    _configure_google(monkeypatch)
    monkeypatch.setattr(google_oauth.settings, field, "")

    with pytest.raises(GoogleAdsOAuthError, match=message):
        build_google_ads_auth_url("state")


@pytest.mark.parametrize(
    ("field", "message"),
    [("META_APP_ID", "META_APP_ID"), ("META_APP_SECRET", "META_APP_SECRET")],
)
def test_meta_auth_url_reports_each_missing_credential(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    message: str,
) -> None:
    _configure_meta(monkeypatch)
    monkeypatch.setattr(meta_oauth.settings, field, "")

    with pytest.raises(MetaOAuthError, match=message):
        build_meta_auth_url("state")


def test_google_ads_auth_url_uses_configured_client_and_callback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_google(monkeypatch)

    auth_url = build_google_ads_auth_url("opaque-state")
    params = parse_qs(urlsplit(auth_url).query)

    assert urlsplit(auth_url).netloc == "accounts.google.com"
    assert params["client_id"] == ["google-client-id"]
    assert params["redirect_uri"] == [GOOGLE_CALLBACK]
    assert params["state"] == ["opaque-state"]
    assert params["scope"] == ["https://www.googleapis.com/auth/adwords"]
    assert "google-client-secret" not in auth_url


def test_meta_auth_url_uses_configured_app_and_callback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_meta(monkeypatch)

    auth_url = build_meta_auth_url("opaque-state")
    params = parse_qs(urlsplit(auth_url).query)

    assert urlsplit(auth_url).netloc == "www.facebook.com"
    assert params["client_id"] == ["meta-app-id"]
    assert params["redirect_uri"] == [META_CALLBACK]
    assert params["state"] == ["opaque-state"]
    assert params["scope"] == ["ads_read"]
    assert "meta-app-secret" not in auth_url


@pytest.mark.parametrize(
    ("oauth_module", "configure", "builder", "redirect_field", "bad_uri", "error"),
    [
        (
            google_oauth,
            _configure_google,
            build_google_ads_auth_url,
            "GOOGLE_ADS_REDIRECT_URI",
            "https://example.com/wrong/callback",
            "/api/integrations/google-ads/callback",
        ),
        (
            meta_oauth,
            _configure_meta,
            build_meta_auth_url,
            "META_REDIRECT_URI",
            "https://example.com/wrong/callback",
            "/api/integrations/meta-ads/callback",
        ),
    ],
)
def test_ads_auth_urls_reject_redirect_uri_not_matching_callback(
    monkeypatch: pytest.MonkeyPatch,
    oauth_module,
    configure,
    builder,
    redirect_field: str,
    bad_uri: str,
    error: str,
) -> None:
    configure(monkeypatch)
    monkeypatch.setattr(oauth_module.settings, redirect_field, bad_uri)

    with pytest.raises((GoogleAdsOAuthError, MetaOAuthError), match=error):
        builder("state")


@pytest.mark.parametrize(
    ("oauth_module", "configure", "builder", "redirect_field"),
    [
        (google_oauth, _configure_google, build_google_ads_auth_url, "GOOGLE_ADS_REDIRECT_URI"),
        (meta_oauth, _configure_meta, build_meta_auth_url, "META_REDIRECT_URI"),
    ],
)
def test_ads_auth_urls_reject_http_callback_outside_local_development(
    monkeypatch: pytest.MonkeyPatch,
    oauth_module,
    configure,
    builder,
    redirect_field: str,
) -> None:
    configure(monkeypatch)
    monkeypatch.setattr(oauth_module.settings, "APP_ENV", "production")

    with pytest.raises((GoogleAdsOAuthError, MetaOAuthError), match="must use HTTPS"):
        builder("state")


def test_settings_fall_back_to_shared_google_oauth_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "shared-google-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "shared-google-secret")
    monkeypatch.setenv("GOOGLE_ADS_CLIENT_ID", "  ")
    monkeypatch.setenv("GOOGLE_ADS_CLIENT_SECRET", "  ")

    settings = Settings()

    assert settings.GOOGLE_ADS_CLIENT_ID == "shared-google-client"
    assert settings.GOOGLE_ADS_CLIENT_SECRET == "shared-google-secret"


@pytest.mark.parametrize(
    ("endpoint", "configure", "field", "route"),
    [
        (
            initiate_google_ads_oauth,
            _configure_google,
            "GOOGLE_ADS_CLIENT_ID",
            "Google Ads",
        ),
        (initiate_meta_ads_oauth, _configure_meta, "META_APP_ID", "Meta Ads"),
    ],
)
def test_connect_endpoint_returns_clear_missing_credential_error(
    monkeypatch: pytest.MonkeyPatch,
    endpoint,
    configure,
    field: str,
    route: str,
) -> None:
    settings_module = google_oauth.settings if route == "Google Ads" else meta_oauth.settings
    configure(monkeypatch)
    monkeypatch.setattr(settings_module, field, "")

    with pytest.raises(HTTPException) as exc_info:
        endpoint(
            merchant=object(),
            store=type("Store", (), {"id": uuid4()})(),
        )

    assert exc_info.value.status_code == 400
    assert field in exc_info.value.detail


@pytest.mark.parametrize(
    ("endpoint", "configure", "expected_host"),
    [
        (initiate_google_ads_oauth, _configure_google, "accounts.google.com"),
        (initiate_meta_ads_oauth, _configure_meta, "www.facebook.com"),
    ],
)
def test_connect_endpoint_returns_authorization_url(
    monkeypatch: pytest.MonkeyPatch,
    endpoint,
    configure,
    expected_host: str,
) -> None:
    configure(monkeypatch)

    response = endpoint(
        merchant=object(),
        store=SimpleNamespace(id=uuid4()),
    )

    assert urlsplit(response["auth_url"]).netloc == expected_host
    assert parse_qs(urlsplit(response["auth_url"]).query)["state"]
