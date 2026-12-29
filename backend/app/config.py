"""Application configuration loaded from environment variables and .env file."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load .env file from project root or backend folder if present
env_paths = [
    Path(__file__).resolve().parent.parent / ".env",
    Path(__file__).resolve().parent.parent.parent / ".env",
]
for p in env_paths:
    if p.exists():
        load_dotenv(p)
        break


def _normalize_database_url(url: str) -> str:
    """Hosting providers hand out ``postgres://``; SQLAlchemy 2 needs ``postgresql://``."""
    return "postgresql://" + url[len("postgres://"):] if url.startswith("postgres://") else url


def _render_url() -> str:
    """Public address Render assigns to this service, if running there."""
    return os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")


class Settings(BaseModel):
    """Central configuration for FunnelLeak AI."""

    APP_ENV: str = Field(
        default_factory=lambda: os.getenv("APP_ENV", "development")
    )

    # ── Database ──────────────────────────────────────────────────────────
    DATABASE_URL: str = Field(
        default_factory=lambda: _normalize_database_url(
            os.getenv("DATABASE_URL", "sqlite:///./funnelleak.db")
        )
    )
    DB_POOL_SIZE: int = Field(default_factory=lambda: int(os.getenv("DB_POOL_SIZE", "10")))
    DB_MAX_OVERFLOW: int = Field(default_factory=lambda: int(os.getenv("DB_MAX_OVERFLOW", "20")))
    DB_POOL_RECYCLE: int = Field(default_factory=lambda: int(os.getenv("DB_POOL_RECYCLE", "1800")))
    DB_POOL_TIMEOUT: int = Field(default_factory=lambda: int(os.getenv("DB_POOL_TIMEOUT", "30")))
    DB_STATEMENT_TIMEOUT_MS: int = Field(
        default_factory=lambda: int(os.getenv("DB_STATEMENT_TIMEOUT_MS", "30000"))
    )
    DB_LOCK_TIMEOUT_MS: int = Field(
        default_factory=lambda: int(os.getenv("DB_LOCK_TIMEOUT_MS", "5000"))
    )
    DB_SSL_MODE: str = Field(default_factory=lambda: os.getenv("DB_SSL_MODE", "").strip())

    # ── Security ──────────────────────────────────────────────────────────
    SECRET_KEY: str = Field(
        default_factory=lambda: os.getenv(
            "SECRET_KEY", "dev-secret-change-in-production"
        )
    )
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default_factory=lambda: int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))
    )
    ENCRYPTION_KEY: str = Field(
        default_factory=lambda: os.getenv("ENCRYPTION_KEY", "")
    )

    # ── App behaviour ─────────────────────────────────────────────────────
    DEMO_MODE: bool = Field(
        default_factory=lambda: os.getenv("DEMO_MODE", "true").lower() in ("true", "1", "yes")
    )
    # Hours between automatic syncs of connected sources; 0 turns them off.
    AUTO_SYNC_HOURS: float = Field(
        default_factory=lambda: float(os.getenv("AUTO_SYNC_HOURS", "0"))
    )
    # Address storefront browsers use to reach this API (needs public HTTPS).
    PUBLIC_API_URL: str = Field(
        default_factory=lambda: os.getenv("PUBLIC_API_URL") or _render_url() or "http://localhost:8000"
    )
    CORS_ORIGINS: str = Field(
        default_factory=lambda: os.getenv("CORS_ORIGINS")
        or _render_url()
        or "http://localhost:5173,http://localhost:3000"
    )
    # Folder holding the built frontend. When it exists the API also serves the
    # web app, so one service and one address is enough for a hosted demo.
    STATIC_DIR: str = Field(default_factory=lambda: os.getenv("STATIC_DIR", ""))

    # ── Outgoing email (password reset, email verification) ───────────────
    # Without SMTP_HOST and SMTP_FROM the app sends no email and hides those flows.
    SMTP_HOST: str = Field(default_factory=lambda: os.getenv("SMTP_HOST", "").strip())
    SMTP_PORT: int = Field(default_factory=lambda: int(os.getenv("SMTP_PORT", "587")))
    SMTP_USERNAME: str = Field(default_factory=lambda: os.getenv("SMTP_USERNAME", ""))
    SMTP_PASSWORD: str = Field(default_factory=lambda: os.getenv("SMTP_PASSWORD", ""))
    SMTP_FROM: str = Field(default_factory=lambda: os.getenv("SMTP_FROM", "").strip())
    SMTP_STARTTLS: bool = Field(
        default_factory=lambda: os.getenv("SMTP_STARTTLS", "true").lower() in ("true", "1", "yes")
    )

    # ── Shopify ───────────────────────────────────────────────────────────
    SHOPIFY_API_KEY: str = Field(
        default_factory=lambda: os.getenv("SHOPIFY_API_KEY", "")
    )
    SHOPIFY_API_SECRET: str = Field(
        default_factory=lambda: os.getenv("SHOPIFY_API_SECRET", "")
    )
    SHOPIFY_SCOPES: str = Field(
        default_factory=lambda: os.getenv(
            "SHOPIFY_SCOPES",
            "read_products,read_orders,read_inventory,read_locations,write_pixels,read_customer_events",
        )
    )
    SHOPIFY_API_VERSION: str = Field(
        default_factory=lambda: os.getenv("SHOPIFY_API_VERSION", "2026-10")
    )
    SHOPIFY_REDIRECT_URI: str = Field(
        default_factory=lambda: os.getenv("SHOPIFY_REDIRECT_URI")
        or f"{_render_url() or 'http://localhost:8000'}/api/shopify/oauth/callback"
    )
    FRONTEND_URL: str = Field(
        default_factory=lambda: os.getenv("FRONTEND_URL") or _render_url() or "http://localhost:5173"
    )

    # ── Google Analytics 4 ────────────────────────────────────────────────
    GOOGLE_CLIENT_ID: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", "")
    )
    GOOGLE_CLIENT_SECRET: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", "")
    )
    GOOGLE_REDIRECT_URI: str = Field(
        default_factory=lambda: os.getenv(
            "GOOGLE_REDIRECT_URI", "http://localhost:8000/api/integrations/ga4/callback"
        )
    )
    GOOGLE_OAUTH_SCOPES: str = Field(
        default_factory=lambda: os.getenv(
            "GOOGLE_OAUTH_SCOPES", "https://www.googleapis.com/auth/analytics.readonly"
        )
    )
    # ── Google Ads (v26 Cloud-Project Access Model) ──────────────────────
    GOOGLE_ADS_CLIENT_ID: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_ADS_CLIENT_ID", "").strip()
        or os.getenv("GOOGLE_CLIENT_ID", "").strip()
    )
    GOOGLE_ADS_CLIENT_SECRET: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_ADS_CLIENT_SECRET", "").strip()
        or os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    )
    GOOGLE_ADS_REDIRECT_URI: str = Field(
        default_factory=lambda: os.getenv(
            "GOOGLE_ADS_REDIRECT_URI", "http://localhost:8000/api/integrations/google-ads/callback"
        )
    )
    GOOGLE_ADS_OAUTH_SCOPES: str = Field(
        default_factory=lambda: os.getenv(
            "GOOGLE_ADS_OAUTH_SCOPES", "https://www.googleapis.com/auth/adwords"
        )
    )
    GOOGLE_ADS_DEVELOPER_TOKEN: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_ADS_DEVELOPER_TOKEN", "").strip()
    )
    GOOGLE_ADS_API_VERSION: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_ADS_API_VERSION", "v26")
    )
    # ── Meta Ads (Marketing API v27.0) ────────────────────────────────────
    META_APP_ID: str = Field(
        default_factory=lambda: os.getenv("META_APP_ID", "")
    )
    META_APP_SECRET: str = Field(
        default_factory=lambda: os.getenv("META_APP_SECRET", "")
    )
    META_REDIRECT_URI: str = Field(
        default_factory=lambda: os.getenv(
            "META_REDIRECT_URI", "http://localhost:8000/api/integrations/meta-ads/callback"
        )
    )
    META_API_VERSION: str = Field(
        default_factory=lambda: os.getenv("META_API_VERSION", "v27.0")
    )

    # ── LLM / AI ──────────────────────────────────────────────────────────
    LLM_PROVIDER: str = Field(
        default_factory=lambda: os.getenv("LLM_PROVIDER", "fallback")
    )
    OPENAI_API_KEY: str = Field(
        default_factory=lambda: os.getenv("OPENAI_API_KEY", "")
    )
    GEMINI_API_KEY: str = Field(
        default_factory=lambda: os.getenv("GEMINI_API_KEY", "")
    )
    GEMINI_MODEL: str = Field(
        default_factory=lambda: os.getenv("GEMINI_MODEL") or os.getenv("LLM_MODEL", "")
    )
    GEMINI_TIMEOUT_SECONDS: int = Field(
        default_factory=lambda: int(os.getenv("GEMINI_TIMEOUT_SECONDS", "30"))
    )
    LLM_MODEL: str = Field(
        default_factory=lambda: os.getenv("LLM_MODEL", "")
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    settings = Settings()
    if settings.APP_ENV.strip().lower() == "production":
        if not settings.SECRET_KEY or settings.SECRET_KEY == "dev-secret-change-in-production":
            raise ValueError("A production SECRET_KEY must be configured.")
        if not settings.ENCRYPTION_KEY:
            raise ValueError("A production ENCRYPTION_KEY must be configured.")
    return settings
