from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.auth import get_current_store
from app.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import ConnectedStore, Merchant
from app.shopify.client import ShopifyApiError
from app.shopify.pixel_install import PixelInstallError, install_web_pixel, missing_scopes

SETTINGS = {"key": "abc.def", "endpoint": "https://api.example.com/api/pixel/events"}


class FakeClient:
    """Answers the three pixel queries; ``script`` can reject the first create/update."""

    shop_domain = "pixel.myshopify.com"

    def __init__(self, existing_id=None, reject_strings=False, taken_once=False):
        self.existing_id = existing_id
        self.reject_strings = reject_strings
        self.taken_once = taken_once
        self.calls = []

    def execute(self, query, variables=None):
        variables = variables or {}
        self.calls.append((query.split("(")[0].split()[-1], variables))
        if "query {" in query:
            if self.existing_id:
                return {"webPixel": {"id": self.existing_id, "settings": "{}"}}
            raise ShopifyApiError("No web pixel was found for this app")
        settings = variables["webPixel"]["settings"]
        if self.taken_once:
            self.taken_once = False
            self.existing_id = "gid://shopify/WebPixel/9"
            return {"webPixelCreate": {"userErrors": [{"code": "TAKEN", "message": "taken"}], "webPixel": None}}
        if self.reject_strings and isinstance(settings, str):
            field = "webPixelUpdate" if "webPixelUpdate" in query else "webPixelCreate"
            return {field: {"userErrors": [{"code": "INVALID_SETTINGS", "message": "bad"}], "webPixel": None}}
        field = "webPixelUpdate" if "webPixelUpdate" in query else "webPixelCreate"
        return {field: {"userErrors": [], "webPixel": {"id": "gid://shopify/WebPixel/1"}}}


def test_creates_pixel_with_string_settings_when_none_exists():
    client = FakeClient()
    assert install_web_pixel(client, SETTINGS) == "gid://shopify/WebPixel/1"
    name, variables = client.calls[-1]
    assert name == "webPixelCreate"
    assert json.loads(variables["webPixel"]["settings"]) == SETTINGS


def test_updates_existing_pixel_instead_of_creating_a_second():
    client = FakeClient(existing_id="gid://shopify/WebPixel/7")
    install_web_pixel(client, SETTINGS)
    name, variables = client.calls[-1]
    assert name == "webPixelUpdate"
    assert variables["id"] == "gid://shopify/WebPixel/7"


def test_falls_back_to_object_settings_when_string_is_rejected():
    client = FakeClient(reject_strings=True)
    assert install_web_pixel(client, SETTINGS)
    assert client.calls[-1][1]["webPixel"]["settings"] == SETTINGS


def test_taken_on_create_switches_to_update():
    client = FakeClient(taken_once=True)
    install_web_pixel(client, SETTINGS)
    assert client.calls[-1][0] == "webPixelUpdate"


def test_rejection_is_reported():
    class Rejecting(FakeClient):
        def execute(self, query, variables=None):
            if "query {" in query:
                return {"webPixel": None}
            return {"webPixelCreate": {"userErrors": [{"code": "X", "message": "nope"}], "webPixel": None}}

    with pytest.raises(PixelInstallError, match="nope"):
        install_web_pixel(Rejecting(), SETTINGS)


def test_missing_scopes():
    assert missing_scopes("read_products,write_pixels") == ["read_customer_events"]
    assert missing_scopes("write_pixels, read_customer_events") == []
    assert missing_scopes(None) == ["write_pixels", "read_customer_events"]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    app.dependency_overrides.clear()
    engine.dispose()


def _store(db, scopes):
    merchant = Merchant(email="inst@example.com", password_hash="x", name="Inst")
    db.add(merchant)
    db.flush()
    store = ConnectedStore(merchant_id=merchant.id, shop_domain="inst.myshopify.com",
                           is_active=True, access_token_encrypted="enc", scopes=scopes)
    db.add(store)
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_store] = lambda: store
    return store


FULL = "read_products,write_pixels,read_customer_events"


def test_install_endpoint_needs_public_https(db, monkeypatch):
    _store(db, FULL)
    monkeypatch.setattr(get_settings(), "PUBLIC_API_URL", "http://localhost:8000")
    response = TestClient(app).post("/api/pixel/install")
    assert response.status_code == 400
    assert "HTTPS" in response.json()["detail"]


def test_install_endpoint_asks_to_reconnect_when_scopes_missing(db, monkeypatch):
    _store(db, "read_products")
    monkeypatch.setattr(get_settings(), "PUBLIC_API_URL", "https://api.example.com")
    response = TestClient(app).post("/api/pixel/install")
    assert response.status_code == 409
    assert "write_pixels" in response.json()["detail"]


def test_install_endpoint_installs_and_config_reports_readiness(db, monkeypatch):
    store = _store(db, FULL)
    monkeypatch.setattr(get_settings(), "PUBLIC_API_URL", "https://api.example.com")
    seen = {}

    def fake_install(client, settings):
        seen.update(settings)
        return "gid://shopify/WebPixel/1"

    monkeypatch.setattr("app.api.pixel.create_store_graphql_client", lambda *_: object())
    monkeypatch.setattr("app.api.pixel.install_web_pixel", fake_install)
    client = TestClient(app)

    response = client.post("/api/pixel/install")
    assert response.status_code == 200
    assert response.json()["status"] == "installed"
    assert seen["endpoint"] == "https://api.example.com/api/pixel/events"
    assert seen["key"].startswith(store.id.hex + ".")

    config = client.get("/api/pixel/config").json()
    assert config["can_install"] is True and config["missing_scopes"] == []


def test_install_endpoint_maps_shopify_failure_to_502(db, monkeypatch):
    _store(db, FULL)
    monkeypatch.setattr(get_settings(), "PUBLIC_API_URL", "https://api.example.com")
    monkeypatch.setattr("app.api.pixel.create_store_graphql_client", lambda *_: object())

    def boom(*_):
        raise ShopifyApiError("Access denied")

    monkeypatch.setattr("app.api.pixel.install_web_pixel", boom)
    assert TestClient(app).post("/api/pixel/install").status_code == 502
