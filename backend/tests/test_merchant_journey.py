"""What a real (non-demo) merchant goes through, from sign-up to recommendations."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api import shopify as shopify_api
from app.database import Base, get_db
from app.engine.leak_detector import LeakDetector
from app.engine.recommendation_engine import RecommendationEngine
from app.llm.providers.fallback import FallbackLLMProvider
from app.main import app
from app.models import (
    ConnectedStore,
    DataSourceConnection,
    DetectedLeak,
    ExternalAnalyticsMetric,
    Product,
    Recommendation,
    StorefrontEvent,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        app.dependency_overrides[get_db] = lambda: session
        yield session
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def fake_shopify(monkeypatch, db):
    """Stand in for Shopify: accept the signature and hand out tokens."""
    merchant = {}
    monkeypatch.setattr("app.database.SessionLocal", lambda: Session(db.get_bind()))
    monkeypatch.setattr(shopify_api, "verify_shopify_hmac", lambda *a: True)
    monkeypatch.setattr(shopify_api, "verify_oauth_state", lambda *a: merchant["id"])
    monkeypatch.setattr(shopify_api, "exchange_code_for_token", lambda *a: {
        "access_token": "a", "refresh_token": "r", "expires_in": 3600,
        "refresh_token_expires_in": 7200, "scope": "read_products"})

    class NoSync:
        def __init__(self, *a): pass
        def sync_all(self, **k): pass

    monkeypatch.setattr(shopify_api, "ShopifySynchronizer", NoSync)
    monkeypatch.setattr(shopify_api, "create_store_graphql_client", lambda *a: None)
    monkeypatch.setattr(shopify_api.ShopifyWebhookManager, "register_all_webhooks", lambda *a: [])
    return merchant


def _register(client, email):
    response = client.post("/api/auth/register", json={"email": email, "password": "secret123"})
    assert response.status_code == 201, response.text
    body = response.json()
    return body["merchant"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


def _connect(client, merchant_id, fake_shopify, shop):
    import uuid
    fake_shopify["id"] = uuid.UUID(merchant_id)
    response = client.get("/api/shopify/oauth/callback", follow_redirects=False,
                          params={"code": "c", "shop": shop, "state": "s", "hmac": "h"})
    assert response.status_code in (302, 307), response.text


def test_new_merchant_is_not_shown_a_made_up_shop(db):
    client = TestClient(app)
    _register(client, "glowskin@example.com")
    _, headers = _register(client, "glowskin@another.com")  # same name before the @

    status = client.get("/api/shopify/status", headers=headers).json()
    assert status["is_active"] is False
    assert status["shop_domain"] == ""


def test_sign_up_name_does_not_block_the_real_shop_owner(db, fake_shopify):
    client = TestClient(app)
    _register(client, "brand@example.com")
    owner_id, headers = _register(client, "owner@example.com")

    authorize = client.post("/api/shopify/oauth/authorize", headers=headers,
                            json={"shop": "brand.myshopify.com"})
    assert authorize.status_code == 200, authorize.text
    _connect(client, owner_id, fake_shopify, "brand.myshopify.com")
    assert client.get("/api/shopify/status", headers=headers).json()["shop_domain"] == "brand.myshopify.com"


def test_analytics_connected_before_shopify_follows_the_merchant(db, fake_shopify):
    client = TestClient(app)
    merchant_id, _ = _register(client, "first@example.com")
    placeholder = db.execute(select(ConnectedStore)).scalar_one()
    db.add(DataSourceConnection(store_id=placeholder.id, provider="posthog",
                                auth_type="personal_api_key", connection_status="connected"))
    db.commit()

    _connect(client, merchant_id, fake_shopify, "real.myshopify.com")

    real = db.execute(select(ConnectedStore).where(
        ConnectedStore.shop_domain == "real.myshopify.com")).scalar_one()
    assert db.execute(select(DataSourceConnection.store_id)).scalar_one() == real.id


def test_credentials_are_not_handed_to_a_new_shop_owner(db, fake_shopify):
    client = TestClient(app)
    _register(client, "old@example.com")
    stale = db.execute(select(ConnectedStore)).scalar_one()
    stale.shop_domain = "taken.myshopify.com"  # left over from the old sign-up behaviour
    db.add(DataSourceConnection(store_id=stale.id, provider="posthog",
                                auth_type="personal_api_key", connection_status="connected"))
    db.commit()
    owner_id, _ = _register(client, "new@example.com")

    _connect(client, owner_id, fake_shopify, "taken.myshopify.com")

    assert db.execute(select(DataSourceConnection)).first() is None


def _store_with_product(db):
    client = TestClient(app)
    _register(client, "data@example.com")
    store = db.execute(select(ConnectedStore)).scalar_one()
    product = Product(store_id=store.id, shopify_product_id="gid://shopify/Product/1",
                      title="Serum", handle="serum", price=20)
    other = Product(store_id=store.id, shopify_product_id="gid://shopify/Product/2",
                    title="Toner", handle="toner", price=20)
    db.add_all([product, other])
    db.commit()
    return store, product, other


def _views(db, store, count, number=1, carts=0):
    now = datetime.now(timezone.utc) - timedelta(days=3)
    for event_type, total in (("product_viewed", count), ("product_added_to_cart", carts)):
        db.add_all(StorefrontEvent(store_id=store.id, event_type=event_type,
                                   session_id=f"s{number}-{i}",
                                   shopify_product_id=f"gid://shopify/Product/{number}",
                                   event_timestamp=now) for i in range(total))
    db.commit()


def test_rerunning_next_day_updates_leaks_and_recommendations(db):
    store, _, _ = _store_with_product(db)
    _views(db, store, 200)
    _views(db, store, 200, number=2, carts=15)
    today = date.today()
    engine = RecommendationEngine(db, store.id, provider=FallbackLLMProvider())

    LeakDetector(db, store.id).run_detection(today - timedelta(days=30), today)
    engine.generate_all_recommendations()
    first_run = len(db.execute(select(Recommendation)).all())
    LeakDetector(db, store.id).run_detection(today - timedelta(days=29), today + timedelta(days=1))
    engine.generate_all_recommendations()

    assert len(db.execute(select(DetectedLeak)).all()) == 1
    live = db.execute(select(Recommendation).where(Recommendation.status != "archived")).all()
    assert len(live) == first_run > 0


def test_posthog_product_data_can_raise_a_product_leak(db):
    store, product, other = _store_with_product(db)
    third = Product(store_id=store.id, shopify_product_id="gid://shopify/Product/3",
                    title="Balm", handle="balm", price=20)
    db.add(third)
    db.flush()
    for healthy in (other, third):
        db.add(ExternalAnalyticsMetric(
            store_id=store.id, provider="posthog", provider_property_id="1",
            report_date=date.today() - timedelta(days=2), dimension_type="product",
            dimension_value=healthy.handle, product_id=healthy.id, mapping_level="product_mapped",
            product_views=300, add_to_carts=15))
    db.add(ExternalAnalyticsMetric(
        store_id=store.id, provider="posthog", provider_property_id="1",
        report_date=date.today() - timedelta(days=2), dimension_type="product",
        dimension_value="1", product_id=product.id, mapping_level="product_mapped",
        product_views=300, add_to_carts=0))
    db.commit()
    today = date.today()

    leaks = LeakDetector(db, store.id).run_detection(today - timedelta(days=30), today)

    assert [(l.leak_type, l.product_id) for l in leaks] == [("low_atc_rate", product.id)]


def test_ga4_product_rows_reach_the_products_table(db):
    from app.engine.analytics_engine import AnalyticsEngine
    from app.integrations.connectors.ga4.products import store_item_report

    store, product, other = _store_with_product(db)
    day = date.today() - timedelta(days=2)

    def row(item_id, name, *values):
        return {"dimensionValues": [{"value": v} for v in (day.strftime("%Y%m%d"), item_id, name)],
                "metricValues": [{"value": str(v)} for v in values]}

    report = {
        "metricHeaders": [{"name": n} for n in
                          ("itemsViewed", "itemsAddedToCart", "itemsCheckedOut", "itemsPurchased")],
        "rows": [row("shopify_IN_1_99", "Serum", 120, 6, 3, 2), row("x-7", "Toner", 80, 4, 0, 0),
                 row("x-8", "Unknown thing", 50, 1, 0, 0)],
    }
    store_item_report(db, store.id, None, "p1", report, day, day)
    store_item_report(db, store.id, None, "p1", report, day, day)  # repeat sync
    db.commit()

    rows = AnalyticsEngine(db, store.id).compute_product_metrics_table(day, day)

    assert {r["product"].title: (r["views"], r["add_to_carts"], r["views_source"]) for r in rows} == {
        "Serum": (120, 6, "ga4"), "Toner": (80, 4, "ga4")}
    assert rows[0]["revenue"] == 0  # GA4 purchases never become Shopify revenue
