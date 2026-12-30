"""SQLAlchemy database setup (synchronous for MVP)."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base class for all ORM models."""

    pass


_settings = get_settings()

connect_args: dict[str, Any] = {}
engine_kwargs: dict[str, Any] = {
    "pool_pre_ping": True,
    "echo": False,
}

if _settings.DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}
else:
    engine_kwargs.update(
        {
            "pool_size": _settings.DB_POOL_SIZE,
            "max_overflow": _settings.DB_MAX_OVERFLOW,
            "pool_recycle": _settings.DB_POOL_RECYCLE,
            "pool_timeout": _settings.DB_POOL_TIMEOUT,
        }
    )
    if _settings.DATABASE_URL.startswith("postgresql"):
        pg_options: list[str] = []
        if _settings.DB_STATEMENT_TIMEOUT_MS > 0:
            pg_options.append(f"-c statement_timeout={_settings.DB_STATEMENT_TIMEOUT_MS}")
        if _settings.DB_LOCK_TIMEOUT_MS > 0:
            pg_options.append(f"-c lock_timeout={_settings.DB_LOCK_TIMEOUT_MS}")
        if pg_options:
            connect_args["options"] = " ".join(pg_options)
        if _settings.DB_SSL_MODE:
            connect_args["sslmode"] = _settings.DB_SSL_MODE

engine = create_engine(
    _settings.DATABASE_URL,
    connect_args=connect_args,
    **engine_kwargs,
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_tables() -> None:
    """Create all tables that don't yet exist.

    Useful for first-run / demo bootstrap.  In production, prefer Alembic
    migrations.
    """
    Base.metadata.create_all(bind=engine)
