from __future__ import annotations

import pytest

from app.config import get_settings
from app.utils import security


def test_invalid_configured_encryption_key_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security.settings, "ENCRYPTION_KEY", "not-a-fernet-key")

    with pytest.raises(ValueError, match="valid URL-safe base64 Fernet key"):
        security._get_fernet_key()


def test_production_requires_an_encryption_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security.settings, "APP_ENV", "production")
    monkeypatch.setattr(security.settings, "ENCRYPTION_KEY", "")

    with pytest.raises(ValueError, match="ENCRYPTION_KEY is required in production"):
        security._get_fernet_key()


def test_production_settings_reject_the_development_jwt_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "dev-secret-change-in-production")
    monkeypatch.setenv("ENCRYPTION_KEY", "configured")
    get_settings.cache_clear()

    try:
        with pytest.raises(ValueError, match="production SECRET_KEY"):
            get_settings()
    finally:
        get_settings.cache_clear()
