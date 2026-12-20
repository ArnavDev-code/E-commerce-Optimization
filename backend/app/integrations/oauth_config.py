"""Shared validation for provider OAuth redirect URI configuration."""

from __future__ import annotations

from urllib.parse import urlsplit


def validate_oauth_redirect_uri(
    *,
    env_name: str,
    redirect_uri: str,
    callback_path: str,
    app_env: str,
) -> str:
    """Validate an OAuth callback URI matches the registered application route."""
    uri = redirect_uri.strip()
    expected_path = callback_path.rstrip("/")
    if not uri:
        raise ValueError(f"{env_name} is not configured.")

    try:
        parsed = urlsplit(uri)
        hostname = parsed.hostname
        parsed.port
    except ValueError as exc:
        raise ValueError(
            f"{env_name} must be a valid absolute URL ending in {expected_path}."
        ) from exc

    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path.rstrip("/") != expected_path
    ):
        raise ValueError(
            f"{env_name} must be an absolute URL ending in {expected_path}, "
            "without credentials, query parameters, or a fragment."
        )

    local_hosts = {"localhost", "127.0.0.1", "::1"}
    local_envs = {"development", "dev", "local", "test", "testing"}
    if parsed.scheme != "https" and not (
        app_env.strip().lower() in local_envs and hostname.lower() in local_hosts
    ):
        raise ValueError(
            f"{env_name} must use HTTPS except for localhost during local development."
        )

    return uri
