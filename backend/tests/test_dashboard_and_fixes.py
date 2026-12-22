"""Regression tests for Part B fixes and Part C/D Overview Dashboard analytics."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from fastapi import BackgroundTasks, HTTPException
from starlette.requests import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import shopify as shopify_api
from app.api.analytics import get_analytics_dashboard
from app.api.auth import get_current_store, register
from app.api.products import list_products
from app.api.shopify import oauth_callback
from app.demo.seed_data import seed_demo_data
from app.models.analytics import ExternalAnalyticsMetric
from app.models.connection import DataSourceConnection
from app.models.leak import DetectedLeak, Recommendation
from app.models.merchant import Merchant
from app.models.order import Order, OrderItem
from app.models.product import Product, ProductVariant
from app.models.store import ConnectedStore
from app.schemas.auth import MerchantRegister
from app.utils.security import encrypt_token, generate_oauth_state, hash_password


def _sign_shopify_params(params: dict[str, str], secret: str) -> str:
    sorted_parts = [f"{k}={params[k]}" for k in sorted(params.keys())]
    msg = "&".join(sorted_parts).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def test_registration_to_shopify_oauth_active_store_and_webhooks(db: Session) -> None:
    """Connecting a real Shopify store after register must deactivate placeholder and register webhooks."""
    reg_res = register(
        MerchantRegister(email="new_merchant@brand.com", password="Password123!", name="Brand"),
        db=db,
    )
    merchant = db.execute(
        select(Merchant).where(Merchant.id == reg_res.merchant.id)
    ).scalar_one()

    placeholder = get_current_store(merchant=merchant, db=db)
    assert placeholder.shop_domain.endswith(".invalid")  # never a real shop
    assert placeholder.access_token_encrypted is None

    shop = "real-boutique.myshopify.com"
    state = generate_oauth_state(merchant.id, shop)
    test_secret = "test-shopify-secret-for-oauth-callback"
    base_params = {
        "code": "auth_code_123",
        "shop": shop,
        "state": state,
        "timestamp": "1710000000",
    }
    sig = _sign_shopify_params(base_params, test_secret)
    query_str = "&".join(f"{k}={v}" for k, v in {**base_params, "hmac": sig}.items())
    fake_request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/shopify/oauth/callback",
            "query_string": query_str.encode("utf-8"),
            "headers": [],
        }
    )
    bg_tasks = BackgroundTasks()

    with patch.object(shopify_api.settings, "SHOPIFY_API_SECRET", test_secret):
        with patch(
            "app.api.shopify.exchange_code_for_token",
            return_value={
                "access_token": "shpat_real_token_123",
                "refresh_token": "shprt_test_refresh_token",
                "expires_in": 3600,
                "refresh_token_expires_in": 7_776_000,
                "scope": "read_products,read_orders",
            },
        ):
            with patch(
                "app.api.shopify.ShopifyWebhookManager.register_all_webhooks",
                return_value=["products/create", "orders/create"],
            ) as mock_webhooks:
                with patch("app.api.shopify.ShopifySynchronizer.sync_all", return_value={"status": "success"}):
                    with patch("app.database.SessionLocal", return_value=db):
                        with patch.object(db, "close", return_value=None):
                            resp = oauth_callback(
                                request=fake_request,
                                background_tasks=bg_tasks,
                                code="auth_code_123",
                                shop=shop,
                                state=state,
                                hmac=sig,
                                db=db,
                            )
                            for task in bg_tasks.tasks:
                                task.func(*task.args, **task.kwargs)

    assert resp.status_code == 307
    assert "connected=true" in resp.headers["location"]
    assert mock_webhooks.called

    # Placeholder must now be inactive, and get_current_store must resolve the real Shopify store
    db.refresh(placeholder)
    assert placeholder.is_active is False

    active_store = get_current_store(merchant=merchant, db=db)
    assert active_store.shop_domain == shop
    assert active_store.is_active is True
    assert active_store.access_token_encrypted is not None


def test_product_contract_exposes_add_to_cart_rate_and_atc_rate(db: Session) -> None:
    """ProductResponse must expose both add_to_cart_rate and atc_rate with matching values."""
    seed_demo_data(db, force_reset=True)
    store = db.execute(
        select(ConnectedStore).where(ConnectedStore.shop_domain == "demo-store.myshopify.com")
    ).scalar_one()

    products = list_products(days=30, store=store, db=db)
    assert len(products) > 0
    with_views = next(p for p in products if p.views > 0)
    assert with_views.add_to_cart_rate is not None
    assert with_views.atc_rate == with_views.add_to_cart_rate
    assert isinstance(with_views.inventory_quantity, int)


def test_dashboard_demo_metrics_and_date_filters(db: Session) -> None:
    """Verify full dashboard metrics, date presets, custom date range, and validation on demo store."""
    seed_demo_data(db, force_reset=True)
    store = db.execute(
        select(ConnectedStore).where(ConnectedStore.shop_domain == "demo-store.myshopify.com")
    ).scalar_one()

    dash_30 = get_analytics_dashboard(days=30, store=store, db=db)
    assert dash_30.is_demo is True
    assert dash_30.shop_domain == "demo-store.myshopify.com"
    assert dash_30.kpis.revenue.value is not None and dash_30.kpis.revenue.value > Decimal("0")
    assert dash_30.kpis.total_orders.value is not None and dash_30.kpis.total_orders.value > Decimal("0")
    assert dash_30.kpis.aov.value is not None and dash_30.kpis.aov.value > Decimal("0")
    assert dash_30.kpis.sessions.available is True
    assert dash_30.kpis.add_to_cart_rate.available is True
    assert dash_30.kpis.checkout_completion_rate.available is True
    assert dash_30.kpis.gross_profit.available is True
    assert len(dash_30.trends) == 31
    assert len(dash_30.funnel_stages) == 5
    assert dash_30.funnel_stages[0].stage == "Sessions"
    assert len(dash_30.products) > 0
    assert dash_30.leak_summary.total_leaks > 0
    assert dash_30.leak_summary.highest_priority_leak is not None
    assert len(dash_30.top_recommendations) > 0
    assert any(i.provider == "shopify" and i.is_connected for i in dash_30.integrations)

    # Today (days=0) and 7D presets
    dash_today = get_analytics_dashboard(days=0, store=store, db=db)
    assert dash_today.period_start == dash_today.period_end
    assert len(dash_today.trends) == 1

    dash_7 = get_analytics_dashboard(days=7, store=store, db=db)
    assert len(dash_7.trends) == 8

    # Custom date range
    end_d = date.today()
    start_d = end_d - timedelta(days=10)
    dash_custom = get_analytics_dashboard(start_date=start_d, end_date=end_d, store=store, db=db)
    assert dash_custom.period_start == start_d
    assert dash_custom.period_end == end_d
    assert dash_custom.previous_period_end == start_d - timedelta(days=1)
    assert len(dash_custom.trends) == 11

    # Invalid custom range rejected
    with pytest.raises(HTTPException) as exc_info:
        get_analytics_dashboard(start_date=end_d, end_date=start_d, store=store, db=db)
    assert exc_info.value.status_code == 400


def test_dashboard_empty_and_unavailable_states_and_merchant_isolation(db: Session) -> None:
    """Empty/live Shopify-only store must report missing behavioral metrics as unavailable and stay isolated."""
    # Merchant A: Live Shopify store with real orders and PostHog sessions (no checkouts, no COGS)
    m_a = Merchant(email="live_a@shop.com", password_hash=hash_password("Pass123!"), is_demo=False)
    m_b = Merchant(email="empty_b@shop.com", password_hash=hash_password("Pass123!"), is_demo=False)
    db.add_all([m_a, m_b])
    db.flush()

    store_a = ConnectedStore(
        merchant_id=m_a.id,
        shop_domain="live-a.myshopify.com",
        access_token_encrypted=encrypt_token("tok_a"),
        is_active=True,
        data_source="shopify",
    )
    store_b = ConnectedStore(
        merchant_id=m_b.id,
        shop_domain="empty-b.myshopify.com",
        is_active=True,
        data_source="shopify",
    )
    db.add_all([store_a, store_b])
    db.flush()

    prod_a = Product(
        store_id=store_a.id,
        shopify_product_id="gid://shopify/Product/111",
        title="Live Serum",
        handle="live-serum",
        price=Decimal("50.00"),
        unit_cost=None,  # Missing COGS
        status="active",
        data_source="shopify",
    )
    db.add(prod_a)
    db.flush()
    db.add(ProductVariant(product_id=prod_a.id, inventory_quantity=3, available=True))

    now_dt = datetime.now(timezone.utc)
    today_d = now_dt.date()
    prev_dt = now_dt - timedelta(days=10)

    # Current period order: $100
    ord_curr = Order(
        store_id=store_a.id,
        shopify_order_id="gid://shopify/Order/9001",
        order_number="#9001",
        total_price=Decimal("100.00"),
        subtotal_price=Decimal("100.00"),
        currency="EUR",
        financial_status="paid",
        order_date=now_dt,
    )
    # Prior period order (for 7-day window starting today-7): $50
    ord_prev = Order(
        store_id=store_a.id,
        shopify_order_id="gid://shopify/Order/9000",
        order_number="#9000",
        total_price=Decimal("50.00"),
        subtotal_price=Decimal("50.00"),
        currency="EUR",
        financial_status="paid",
        order_date=prev_dt,
    )
    # Cancelled order (must be excluded!)
    ord_cancelled = Order(
        store_id=store_a.id,
        shopify_order_id="gid://shopify/Order/9002",
        order_number="#9002",
        total_price=Decimal("999.00"),
        subtotal_price=Decimal("999.00"),
        currency="EUR",
        financial_status="voided",
        cancelled_at=now_dt,
        order_date=now_dt,
    )
    db.add_all([ord_curr, ord_prev, ord_cancelled])
    db.flush()
    db.add(
        OrderItem(
            order_id=ord_curr.id,
            product_id=prod_a.id,
            title="Live Serum",
            quantity=2,
            price=Decimal("50.00"),
        )
    )

    # PostHog store-level behavioral data for Store A (no checkouts tracked)
    db.add(
        ExternalAnalyticsMetric(
            store_id=store_a.id,
            provider="posthog",
            provider_property_id="42",
            report_date=today_d,
            dimension_type="overall",
            dimension_value="",
            sessions=100,
            users=90,
            product_views=80,
            add_to_carts=8,
            checkouts=None,
        )
    )
    db.commit()

    dash_a = get_analytics_dashboard(days=7, store=store_a, db=db)
    assert dash_a.is_demo is False
    assert dash_a.currency == "EUR"
    assert dash_a.kpis.revenue.value == Decimal("100.00")
    assert dash_a.kpis.revenue.previous_value == Decimal("50.00")
    assert dash_a.kpis.revenue.change_pct == Decimal("100.0")
    assert dash_a.kpis.total_orders.value == Decimal("1")
    assert dash_a.kpis.sessions.value == Decimal("100")
    assert dash_a.kpis.add_to_cart_rate.value == Decimal("10.00")
    assert dash_a.kpis.checkout_completion_rate.available is False
    assert dash_a.kpis.checkout_completion_rate.value is None
    assert dash_a.kpis.gross_profit.available is False
    assert dash_a.products[0].inventory_quantity == 3
    assert dash_a.products[0].performance_status == "low_stock"

    # Merchant B (empty store) sees zero Merchant A data and unavailable behavioral metrics
    dash_b = get_analytics_dashboard(days=30, store=store_b, db=db)
    assert dash_b.is_demo is False
    assert dash_b.kpis.revenue.value == Decimal("0.00")
    assert dash_b.kpis.total_orders.value == Decimal("0")
    assert dash_b.kpis.sessions.available is False
    assert dash_b.kpis.conversion_rate.available is False
    assert dash_b.kpis.add_to_cart_rate.available is False
    assert dash_b.kpis.checkout_completion_rate.available is False
    assert len(dash_b.products) == 0
    assert dash_b.leak_summary.total_leaks == 0
