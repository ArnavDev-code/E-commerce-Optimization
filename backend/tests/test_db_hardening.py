"""Tests for production database hardening (pooling, indexes, unique guards, and migration 014)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import ConnectedStore, Merchant, Product, StorefrontEvent


def test_migration_014_upgrade_and_downgrade(tmp_path, monkeypatch):
    """Migration 014 upgrades cleanly, enforces partial uniqueness, and downgrades cleanly."""
    db_path = tmp_path / "migration_test.db"
    db_url = f"sqlite:///{db_path}"

    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    monkeypatch.setenv("DATABASE_URL", db_url)

    from app.config import get_settings

    get_settings.cache_clear()
    try:
        command.upgrade(cfg, "head")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        product_indexes = {idx["name"] for idx in inspector.get_indexes("products")}
        assert "ix_products_store_status" in product_indexes
        assert "uq_products_store_shopify_id" in product_indexes

        order_indexes = {idx["name"] for idx in inspector.get_indexes("orders")}
        assert "ix_orders_shopify_order_id" in order_indexes
        assert "ix_orders_store_order_date" in order_indexes
        assert "uq_orders_store_shopify_id" in order_indexes

        event_indexes = {idx["name"] for idx in inspector.get_indexes("storefront_events")}
        assert "ix_storefront_events_session_id" in event_indexes
        assert "ix_storefront_events_event_timestamp" in event_indexes

        with Session(engine) as session:
            merchant = Merchant(email="dbtest@example.com", password_hash="hash", name="DB Test")
            session.add(merchant)
            session.flush()
            store = ConnectedStore(merchant_id=merchant.id, shop_domain="dbtest.myshopify.com")
            session.add(store)
            session.flush()

            long_url = "https://example.com/products/test?" + ("utm_source=test&" * 100)
            assert len(long_url) > 1000

            session.add(
                Product(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    shopify_product_id="gid://shopify/Product/1",
                    title="Test Product",
                    price=Decimal("19.99"),
                    image_url=long_url,
                )
            )
            session.add(
                StorefrontEvent(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    event_type="product_viewed",
                    page_url=long_url,
                    event_timestamp=datetime.now(timezone.utc),
                )
            )
            session.commit()

            # Duplicate shopify_product_id in the same store must fail
            session.add(
                Product(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    shopify_product_id="gid://shopify/Product/1",
                    title="Duplicate Product",
                    price=Decimal("19.99"),
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

        engine.dispose()

        command.downgrade(cfg, "013_account_tokens_email_verify")
        command.upgrade(cfg, "head")
    finally:
        get_settings.cache_clear()
