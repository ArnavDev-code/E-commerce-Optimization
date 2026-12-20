from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.auth import get_current_store
from app.api.pixel import make_pixel_key
from app.database import Base, get_db
from app.engine.analytics_engine import AnalyticsEngine
from app.main import app
from app.models import ConnectedStore, Merchant, Product, StorefrontEvent


@pytest.fixture
def db():
    """One shared connection: TestClient serves requests on another thread."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def _setup(db):
    merchant = Merchant(email="pixel@example.com", password_hash="x", name="Pixel")
    db.add(merchant)
    db.flush()
    store = ConnectedStore(merchant_id=merchant.id, shop_domain="pixel.myshopify.com", is_active=True)
    db.add(store)
    db.flush()
    for number in (1, 2):
        db.add(Product(store_id=store.id, shopify_product_id=f"gid://shopify/Product/{number}",
                       title=f"P{number}", handle=f"p{number}", price=10))
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    return store


def _post(client, store, **overrides):
    body = {
        "key": make_pixel_key(store.id),
        "event_id": "e1",
        "event_type": "product_viewed",
        "client_id": "browser-1",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "product_ids": ["1"],
        "page_url": "https://pixel.myshopify.com/products/p1?email=a%40b.com",
        "user_agent": "Mozilla/5.0 (iPhone) Mobile",
        **overrides,
    }
    return client.post("/api/pixel/events", content=json.dumps(body),
                       headers={"Content-Type": "text/plain", "Origin": "null"})


def test_event_is_stored_once_and_feeds_product_metrics(db):
    store = _setup(db)
    try:
        client = TestClient(app)
        now = datetime.now(timezone.utc)
        assert _post(client, store, timestamp=now.isoformat()).json() == {"stored": 1}
        assert _post(client, store, timestamp=now.isoformat()).json() == {"stored": 0}

        saved = db.execute(select(StorefrontEvent)).scalar_one()
        assert saved.shopify_product_id == "gid://shopify/Product/1"
        assert saved.device_category == "mobile"
        assert saved.traffic_source == "direct"
        assert "email" not in saved.page_url
        assert "browser-1" not in saved.session_id

        rows = AnalyticsEngine(db, store.id).compute_product_metrics_table(
            now.date() - timedelta(days=1), now.date() + timedelta(days=1))
        assert {r["product"].title: r["views"] for r in rows} == {"P1": 1, "P2": 0}
    finally:
        app.dependency_overrides.clear()


def test_multi_product_checkout_counts_once_for_the_store(db):
    store = _setup(db)
    try:
        response = _post(TestClient(app), store, event_type="checkout_started", product_ids=["1", "2"])
        assert response.json() == {"stored": 2}
        today = datetime.now(timezone.utc).date()
        engine = AnalyticsEngine(db, store.id)
        rows = engine.compute_product_metrics_table(today - timedelta(days=1), today + timedelta(days=1))
        assert [r["checkout_starts"] for r in rows] == [1, 1]
        funnel = engine.compute_funnel_breakdown(today - timedelta(days=1), today + timedelta(days=1))
        assert funnel.stages[2].count == 1
    finally:
        app.dependency_overrides.clear()


def test_rejects_bad_key_type_time_and_inactive_store(db):
    store = _setup(db)
    try:
        client = TestClient(app)
        assert _post(client, store, key=f"{store.id.hex}.wrong").status_code == 401
        assert _post(client, store, event_type="made_up").status_code == 400
        old = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        assert _post(client, store, timestamp=old).status_code == 400
        store.is_active = False
        db.commit()
        assert _post(client, store).status_code == 401
        assert db.execute(select(StorefrontEvent)).first() is None
    finally:
        app.dependency_overrides.clear()


def test_config_returns_snippet_for_current_store(db):
    store = _setup(db)
    app.dependency_overrides[get_current_store] = lambda: store
    try:
        config = TestClient(app).get("/api/pixel/config").json()
        assert make_pixel_key(store.id) in config["snippet"]
        assert config["publicly_reachable"] is False
    finally:
        app.dependency_overrides.clear()
