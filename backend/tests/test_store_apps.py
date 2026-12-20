"""Klaviyo, Judge.me and Clarity connectors with mocked provider responses."""

from datetime import date

import pytest

from app.integrations.connectors.store_apps.connectors import (
    ClarityConnector,
    JudgeMeConnector,
    KlaviyoConnector,
    StoreAppError,
)
from tests.test_merchant_journey import _store_with_product, db  # noqa: F401 (fixture)


def _mock(monkeypatch, connector_class, *payloads):
    replies = list(payloads)

    def fake_get(self, url, **kwargs):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(connector_class, "_get", fake_get)


def _flow(name, status="live"):
    return {"attributes": {"name": name, "status": status, "archived": False}}


def test_klaviyo_reports_missing_flows_and_keeps_key_encrypted(db, monkeypatch):
    store, _, _ = _store_with_product(db)
    _mock(monkeypatch, KlaviyoConnector, {
        "data": [_flow("Abandoned Cart Reminder"), _flow("Welcome", status="draft")],
        "links": {"next": None}})

    connector = KlaviyoConnector(db, store.id)
    assert connector.connect("pk_secret_value").success

    findings = " ".join(connector.get_sync_status()["findings"])
    assert "welcome" in findings and "abandoned cart" not in findings
    assert "pk_secret_value" not in connector.get_connection().encrypted_access_token


def test_klaviyo_never_follows_a_link_to_another_host(db, monkeypatch):
    store, _, _ = _store_with_product(db)
    _mock(monkeypatch, KlaviyoConnector, {"data": [], "links": {"next": "https://evil.example/x"}})

    assert not KlaviyoConnector(db, store.id).connect("pk_key").success


def test_judgeme_summarises_reviews_per_product_and_reaches_evidence(db, monkeypatch):
    from app.engine.cro.evidence_builder import EvidenceBuilder
    from app.models.leak import DetectedLeak

    store, product, _ = _store_with_product(db)
    store.shop_domain = "test-shop.myshopify.com"
    db.commit()
    review = lambda rating, hidden=False: {"product_external_id": 1, "rating": rating, "hidden": hidden}
    _mock(monkeypatch, JudgeMeConnector, {"reviews": [review(2), review(3), review(5), review(1, True)]})

    assert JudgeMeConnector(db, store.id).connect("token").success

    leak = DetectedLeak(
        store_id=store.id, product_id=product.id, leak_type="product_low_atc",
        metric_affected="atc_rate", observed_value=1, baseline_value=5, sample_size=100,
        severity="high", evidence_quality="strong", reason="test",
        period_start=date.today(), period_end=date.today())
    db.add(leak)
    db.commit()
    evidence = {item.metric_name: item.observed_value
                for item in EvidenceBuilder(db, store.id).build_for_leak(leak).items}

    assert evidence["judgeme_product_review_count"] == "3"
    assert evidence["judgeme_product_average_rating"] == "3.3 of 5"


def test_clarity_weights_urls_by_sessions(db, monkeypatch):
    store, product, _ = _store_with_product(db)
    product.handle = "serum"
    db.commit()
    base = "https://shop.example/products/serum"
    _mock(monkeypatch, ClarityConnector, [
        {"metricName": "Traffic", "information": [
            {"URL": base, "totalSessionCount": "90"}, {"URL": base + "?v=1", "totalSessionCount": "10"}]},
        {"metricName": "RageClickCount", "information": [
            {"URL": base, "sessionsWithMetricPercentage": 10},
            {"URL": base + "?v=1", "sessionsWithMetricPercentage": 0}]},
    ])

    connector = ClarityConnector(db, store.id)
    assert connector.connect("token").success

    values = connector.get_connection().config_json["snapshot"]["products"][str(product.id)]
    assert values["sessions_with_rage_clicks_pct"] == "9.0%"
    assert connector.get_sync_status()["findings"] == ["Serum: rage clicks in 9% of sessions."]


def test_failed_sync_keeps_last_data_and_disconnect_clears_it(db, monkeypatch):
    store, _, _ = _store_with_product(db)
    _mock(monkeypatch, KlaviyoConnector, {"data": []}, StoreAppError("Klaviyo rate limit reached."))
    connector = KlaviyoConnector(db, store.id)
    connector.connect("pk_key")
    before = connector.get_sync_status()["findings"]

    assert not connector.incremental_sync().success
    assert connector.get_sync_status()["findings"] == before
    assert connector.get_sync_status()["last_sync_error"] == "Klaviyo rate limit reached."

    connector.disconnect()
    assert connector.get_connection().encrypted_access_token is None
    assert connector.get_sync_status()["findings"] == []


def test_app_findings_become_suggestions(db, monkeypatch):
    from app.integrations.connectors.store_apps.suggestions import build_suggestions

    store, _, _ = _store_with_product(db)
    store.shop_domain = "test-shop.myshopify.com"
    db.commit()
    _mock(monkeypatch, KlaviyoConnector, {"data": [_flow("Welcome series")]})
    _mock(monkeypatch, JudgeMeConnector, {"reviews": [
        {"product_external_id": 1, "rating": 2} for _ in range(3)]})
    KlaviyoConnector(db, store.id).connect("pk_key")
    JudgeMeConnector(db, store.id).connect("token")

    found = {item["id"]: item for item in build_suggestions(db, store.id)}

    assert "klaviyo:abandoned cart or checkout" in found and "klaviyo:welcome" not in found
    assert found["judgeme:low-rating"]["products"] == ["Serum (2.0 of 5, 3 reviews)"]
    assert found["judgeme:no-reviews"]["products"] == ["Toner"]

    KlaviyoConnector(db, store.id).disconnect()
    assert not [i for i in build_suggestions(db, store.id) if i["source"] == "klaviyo"]
