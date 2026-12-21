"""Password reset, email verification, account settings, data export/erasure, Shopify redact."""

from __future__ import annotations

import base64
import hashlib
import hmac as hmac_lib
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api import auth as auth_api
from app.api import shopify as shopify_api
from app.database import Base, get_db
from app.main import app
from app.models import (
    AccountToken,
    ConnectedStore,
    DataSourceConnection,
    Merchant,
    Order,
    OrderItem,
    Product,
    ProductVariant,
    Recommendation,
)
from app.utils.security import encrypt_token

PASSWORD = "secret123"


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        app.dependency_overrides[get_db] = lambda: session
        yield session
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def client(db):
    auth_api._failed_logins.clear()
    auth_api._reset_requests.clear()
    return TestClient(app)


@pytest.fixture
def outbox():
    """Pretend email is configured and capture what would be sent."""
    sent: list[tuple[str, str, str]] = []
    with patch.object(auth_api, "email_enabled", return_value=True), \
         patch.object(auth_api, "queue_email", lambda to, subject, body: sent.append((to, subject, body))):
        yield sent


def _register(client, email="owner@example.com", password=PASSWORD):
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    body = response.json()
    return body["merchant"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


def _token_from(message: str) -> str:
    return re.search(r"token=([\w-]+)", message).group(1)


def _login(client, email, password):
    return client.post("/api/auth/login", json={"email": email, "password": password})


# ── Password reset ───────────────────────────────────────────────────────────


def test_password_must_be_at_least_eight_characters(client):
    response = client.post("/api/auth/register", json={"email": "a@b.co", "password": "short"})
    assert response.status_code == 422


def test_options_report_whether_email_is_available(client, outbox):
    assert client.get("/api/auth/options").json()["email_enabled"] is True
    with patch.object(auth_api, "email_enabled", return_value=False):
        assert client.get("/api/auth/options").json()["email_enabled"] is False


def test_reset_flow_changes_the_password_once(client, outbox):
    _register(client)
    outbox.clear()

    response = client.post("/api/auth/forgot-password", json={"email": "owner@example.com"})
    assert response.status_code == 200
    assert len(outbox) == 1 and outbox[0][0] == "owner@example.com"
    token = _token_from(outbox[0][2])

    assert client.post("/api/auth/reset-password", json={"token": token, "password": "brand-new-pass"}).status_code == 200
    assert _login(client, "owner@example.com", "brand-new-pass").status_code == 200
    assert _login(client, "owner@example.com", PASSWORD).status_code == 401

    again = client.post("/api/auth/reset-password", json={"token": token, "password": "another-pass-1"})
    assert again.status_code == 400  # a link works only once


def test_reset_token_is_stored_hashed_and_expires(client, db, outbox):
    _register(client)
    outbox.clear()
    client.post("/api/auth/forgot-password", json={"email": "owner@example.com"})
    token = _token_from(outbox[0][2])

    record = db.execute(select(AccountToken)).scalars().all()[-1]
    assert record.token_hash != token and token not in record.token_hash

    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    response = client.post("/api/auth/reset-password", json={"token": token, "password": "brand-new-pass"})
    assert response.status_code == 400
    assert _login(client, "owner@example.com", PASSWORD).status_code == 200


def test_a_newer_reset_link_replaces_the_older_one(client, outbox):
    _register(client)
    outbox.clear()
    client.post("/api/auth/forgot-password", json={"email": "owner@example.com"})
    client.post("/api/auth/forgot-password", json={"email": "owner@example.com"})
    first, second = (_token_from(m[2]) for m in outbox)
    assert client.post("/api/auth/reset-password", json={"token": first, "password": "brand-new-pass"}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"token": second, "password": "brand-new-pass"}).status_code == 200


def test_forgot_password_does_not_reveal_which_emails_have_accounts(client, outbox):
    _register(client)
    outbox.clear()
    known = client.post("/api/auth/forgot-password", json={"email": "owner@example.com"})
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert [m[0] for m in outbox] == ["owner@example.com"]


def test_reset_requests_are_rate_limited(client, outbox):
    _register(client)
    outbox.clear()
    for _ in range(auth_api.MAX_RESET_REQUESTS + 3):
        assert client.post("/api/auth/forgot-password", json={"email": "owner@example.com"}).status_code == 200
    assert len(outbox) == auth_api.MAX_RESET_REQUESTS


def test_reset_is_unavailable_without_email_and_a_reset_clears_the_lockout(client, outbox):
    _register(client)
    with patch.object(auth_api, "email_enabled", return_value=False):
        assert client.post("/api/auth/forgot-password", json={"email": "owner@example.com"}).status_code == 503

    for _ in range(auth_api.MAX_FAILED_LOGINS):
        _login(client, "owner@example.com", "wrong-password")
    assert _login(client, "owner@example.com", PASSWORD).status_code == 429

    outbox.clear()
    client.post("/api/auth/forgot-password", json={"email": "owner@example.com"})
    client.post("/api/auth/reset-password", json={"token": _token_from(outbox[0][2]), "password": "brand-new-pass"})
    assert _login(client, "owner@example.com", "brand-new-pass").status_code == 200


def test_demo_account_cannot_be_reset(client, db, outbox):
    client.post("/api/auth/demo")
    outbox.clear()
    client.post("/api/auth/forgot-password", json={"email": "demo@funnelleak.ai"})
    assert outbox == []


# ── Email verification ───────────────────────────────────────────────────────


def test_registration_sends_a_confirmation_that_verifies_the_email(client, db, outbox):
    _, headers = _register(client)
    assert len(outbox) == 1 and "verify-email" in outbox[0][2]
    assert client.get("/api/auth/me", headers=headers).json()["email_verified_at"] is None

    token = _token_from(outbox[0][2])
    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 200
    assert client.get("/api/auth/me", headers=headers).json()["email_verified_at"] is not None
    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 400

    assert client.post("/api/auth/resend-verification", headers=headers).json()["message"].startswith("Your email is already")


def test_resend_verification_sends_a_fresh_link(client, outbox):
    _, headers = _register(client)
    outbox.clear()
    assert client.post("/api/auth/resend-verification", headers=headers).status_code == 200
    assert len(outbox) == 1
    with patch.object(auth_api, "email_enabled", return_value=False):
        assert client.post("/api/auth/resend-verification", headers=headers).status_code == 503


def test_registration_sends_nothing_when_email_is_off(client):
    sent = []
    with patch.object(auth_api, "email_enabled", return_value=False), \
         patch.object(auth_api, "queue_email", lambda *a: sent.append(a)):
        _register(client)
    assert sent == []


# ── Settings ─────────────────────────────────────────────────────────────────


def test_profile_and_password_changes(client):
    _, headers = _register(client)
    assert client.patch("/api/account/profile", headers=headers, json={"name": "  Glow Skin "}).json()["name"] == "Glow Skin"

    wrong = client.post("/api/account/change-password", headers=headers,
                        json={"current_password": "nope-nope", "new_password": "brand-new-pass"})
    assert wrong.status_code == 400
    same = client.post("/api/account/change-password", headers=headers,
                       json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert same.status_code == 400
    ok = client.post("/api/account/change-password", headers=headers,
                     json={"current_password": PASSWORD, "new_password": "brand-new-pass"})
    assert ok.status_code == 200
    assert _login(client, "owner@example.com", "brand-new-pass").status_code == 200


def test_demo_account_settings_are_read_only(client):
    headers = {"Authorization": f"Bearer {client.post('/api/auth/demo').json()['access_token']}"}
    assert client.patch("/api/account/profile", headers=headers, json={"name": "x"}).status_code == 403
    assert client.post("/api/account/delete", headers=headers,
                       json={"password": "demo123", "confirm_email": "demo@funnelleak.ai"}).status_code == 403


def _seed_store(db: Session, merchant_id: str, domain: str = "glow.myshopify.com") -> ConnectedStore:
    import uuid
    store = ConnectedStore(
        merchant_id=uuid.UUID(merchant_id), platform="shopify", shop_domain=domain, is_active=True,
        access_token_encrypted=encrypt_token("shpat_SECRET_TOKEN"), data_source="shopify",
    )
    db.add(store)
    db.flush()
    product = Product(store_id=store.id, shopify_product_id="gid://p/1", title="Serum", price=Decimal("20"))
    db.add(product)
    db.flush()
    variant = ProductVariant(product_id=product.id, shopify_variant_id="gid://v/1", title="Default", price=Decimal("20"))
    order = Order(store_id=store.id, shopify_order_id="gid://o/1", order_number="#1",
                  total_price=Decimal("20"), subtotal_price=Decimal("20"),
                  financial_status="paid", fulfillment_status="unfulfilled",
                  order_date=datetime.now(timezone.utc))
    db.add_all([variant, order])
    db.flush()
    db.add(OrderItem(order_id=order.id, product_id=product.id, title="Serum", quantity=1, price=Decimal("20")))
    db.add(DataSourceConnection(store_id=store.id, provider="mixpanel", auth_type="service_account",
                                encrypted_access_token=encrypt_token("mp-SECRET"), connection_status="connected"))
    db.add(Recommendation(store_id=store.id, title="Fix cart", priority="high",
                          detected_problem="p", suggested_action="a", status="new",
                          supporting_evidence={}, business_reason="b", metric_to_monitor="m"))
    db.commit()
    return store


def _count(db: Session, model) -> int:
    return db.execute(select(func.count()).select_from(model)).scalar()


def test_export_contains_the_data_but_no_credentials(client, db):
    merchant_id, headers = _register(client)
    _seed_store(db, merchant_id)
    response = client.get("/api/account/export", headers=headers)
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    text = response.text
    assert "glow.myshopify.com" in text and "Fix cart" in text and "owner@example.com" in text
    for secret in ("shpat_SECRET_TOKEN", "mp-SECRET", "password_hash"):
        assert secret not in text
    glow = next(st for st in response.json()["stores"] if st["shop_domain"] == "glow.myshopify.com")
    assert glow["record_counts"]["orders"] == 1 and glow["connections"][0]["provider"] == "mixpanel"


def test_deleting_the_account_erases_everything(client, db, outbox):
    merchant_id, headers = _register(client)
    _seed_store(db, merchant_id)
    other_id, _ = _register(client, "other@example.com")
    _seed_store(db, other_id, "other.myshopify.com")

    bad = client.post("/api/account/delete", headers=headers,
                      json={"password": "wrong-pass", "confirm_email": "owner@example.com"})
    assert bad.status_code == 400
    mismatch = client.post("/api/account/delete", headers=headers,
                           json={"password": PASSWORD, "confirm_email": "someone@else.com"})
    assert mismatch.status_code == 400
    assert _count(db, Merchant) == 2

    ok = client.post("/api/account/delete", headers=headers,
                     json={"password": PASSWORD, "confirm_email": "OWNER@example.com"})
    assert ok.status_code == 200

    assert db.execute(select(Merchant).where(Merchant.email == "owner@example.com")).first() is None
    assert db.execute(select(ConnectedStore).where(ConnectedStore.shop_domain == "glow.myshopify.com")).first() is None
    # Exactly the other merchant's rows remain: nothing of the deleted one is left behind.
    assert _count(db, Merchant) == 1
    assert _count(db, Order) == 1 and _count(db, OrderItem) == 1
    assert _count(db, Product) == 1 and _count(db, ProductVariant) == 1
    assert _count(db, Recommendation) == 1 and _count(db, DataSourceConnection) == 1
    assert _count(db, AccountToken) == 1  # only the other merchant's confirmation token
    assert client.get("/api/auth/me", headers=headers).status_code == 401


# ── Shopify privacy callbacks ────────────────────────────────────────────────


def _sign(secret: str, body: bytes) -> str:
    return base64.b64encode(hmac_lib.new(secret.encode(), body, hashlib.sha256).digest()).decode()


def test_shop_redact_erases_the_shop_but_keeps_the_login_usable(client, db, outbox):
    merchant_id, headers = _register(client)
    _seed_store(db, merchant_id)
    body = b'{"shop_domain": "glow.myshopify.com"}'

    with patch.object(shopify_api.settings, "SHOPIFY_API_SECRET", "test-secret"):
        rejected = client.post("/api/shopify/compliance/shop/redact", content=body,
                               headers={"X-Shopify-Hmac-Sha256": "bad", "X-Shopify-Shop-Domain": "glow.myshopify.com"})
        assert rejected.status_code == 401
        assert _count(db, Order) == 1

        ok = client.post("/api/shopify/compliance/shop/redact", content=body, headers={
            "X-Shopify-Hmac-Sha256": _sign("test-secret", body),
            "X-Shopify-Shop-Domain": "glow.myshopify.com",
        })
    assert ok.status_code == 200

    assert db.execute(select(ConnectedStore).where(ConnectedStore.shop_domain == "glow.myshopify.com")).first() is None
    for model in (Order, OrderItem, Product, ProductVariant, Recommendation, DataSourceConnection):
        assert _count(db, model) == 0
    assert _login(client, "owner@example.com", PASSWORD).status_code == 200
    assert client.get("/api/shopify/status", headers=headers).status_code == 200  # still has a store to land on


def test_customer_privacy_callbacks_require_a_valid_signature(client):
    with patch.object(shopify_api.settings, "SHOPIFY_API_SECRET", "test-secret"):
        for path in ("customers/data_request", "customers/redact"):
            assert client.post(f"/api/shopify/compliance/{path}", content=b"{}",
                               headers={"X-Shopify-Hmac-Sha256": "bad"}).status_code == 401
            body = b"{}"
            assert client.post(f"/api/shopify/compliance/{path}", content=body,
                               headers={"X-Shopify-Hmac-Sha256": _sign("test-secret", body)}).status_code == 200


# ── Shopify-initiated install ────────────────────────────────────────────────


def test_install_entry_redirects_to_connect_with_the_shop(client):
    params = {"shop": "glow.myshopify.com", "timestamp": "1"}
    message = "&".join(f"{k}={v}" for k, v in sorted(params.items())).encode()
    signature = hmac_lib.new(b"test-secret", message, hashlib.sha256).hexdigest()

    with patch.object(shopify_api.settings, "SHOPIFY_API_SECRET", "test-secret"):
        ok = client.get("/api/shopify/install", params={**params, "hmac": signature}, follow_redirects=False)
        assert ok.status_code in (302, 307)
        assert ok.headers["location"].endswith("/connect?shop=glow.myshopify.com")

        forged = client.get("/api/shopify/install", params={**params, "hmac": "0" * 64}, follow_redirects=False)
        assert forged.status_code == 401
        evil = {"shop": "evil.example.com", "timestamp": "1"}
        evil_sig = hmac_lib.new(
            b"test-secret", "&".join(f"{k}={v}" for k, v in sorted(evil.items())).encode(), hashlib.sha256
        ).hexdigest()
        assert client.get("/api/shopify/install", params={**evil, "hmac": evil_sig},
                          follow_redirects=False).status_code == 400
