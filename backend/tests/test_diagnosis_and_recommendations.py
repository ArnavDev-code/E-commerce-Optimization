"""Tests for LLM diagnosis engine, prioritized recommendation engine, and scoring models."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import List

import pytest
from sqlalchemy.orm import Session

from app.api.leaks import diagnose_leak_endpoint, get_leak_diagnosis_endpoint
from app.api.recommendations import (
    generate_recommendations,
    get_recommendation_detail,
    list_recommendations,
    update_recommendation_status,
)
from app.demo.seed_data import seed_demo_data
from app.engine.diagnosis_engine import DiagnosisEngine
from app.engine.leak_detector import LeakDetectionConfig, LeakDetector
from app.engine.recommendation_engine import RecommendationEngine
from app.llm.providers.fallback import FallbackLLMProvider
from app.models.leak import AIDiagnosis, DetectedLeak, Recommendation
from app.models.merchant import Merchant
from app.models.product import Product, ProductVariant
from app.models.store import ConnectedStore
from app.schemas.recommendations import (
    RecommendationGenerateRequest,
    RecommendationStatusUpdate,
)


def _ensure_leaks(db: Session, store: ConnectedStore) -> List[DetectedLeak]:
    """Helper to detect and return leaks across all 4 rules."""
    end_date = date.today()
    start_date = end_date - timedelta(days=30)
    detector = LeakDetector(
        db,
        store.id,
        config=LeakDetectionConfig(
            min_sample_views=40,
            min_sample_atcs=15,
            min_sample_checkouts=10,
        ),
    )
    return detector.run_detection(start_date, end_date, save_to_db=True)


def test_diagnose_all_4_leak_rules(db: Session) -> None:
    """Verify diagnosis engine outputs structured facts vs hypotheses for all 4 initial leak rules."""
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None

    leaks = _ensure_leaks(db, store)
    assert len(leaks) >= 4

    engine = DiagnosisEngine(db, store.id, provider=FallbackLLMProvider())
    leak_types_seen = set()

    for leak in leaks:
        diag = engine.diagnose_leak(leak.id, save_to_db=True)
        leak_types_seen.add(leak.leak_type)

        # 1. Confirmed observations (facts directly supported by database records)
        assert len(diag.evidence) >= 1
        for obs in diag.evidence:
            assert "metric" in obs
            assert "observed_value" in obs
            assert "baseline_value" in obs
            assert obs["sample_size"] > 0

        # 2. Hypotheses (distinct from facts, marked with likelihood)
        assert len(diag.possible_explanations) >= 1
        for hyp in diag.possible_explanations:
            assert "hypothesis" in hyp
            assert "supporting_signals" in hyp
            assert hyp["likelihood"] in ("high", "medium", "low")

        # 3. Missing information & recommended investigation
        assert len(diag.missing_information) >= 1
        assert len(diag.recommended_investigation) >= 1
        assert len(diag.recommended_actions) >= 1

        # 4. Status and confidence
        assert diag.confidence_level in ("high", "medium", "low")
        assert diag.is_fallback is True

    # Confirm all 4 rules were diagnosed
    assert "low_atc_rate" in leak_types_seen
    assert "atc_rate_decline" in leak_types_seen
    assert "high_atc_low_checkout" in leak_types_seen
    assert "low_purchase_completion" in leak_types_seen


def test_recommendation_prioritization_and_profit_scoring(db: Session) -> None:
    """Verify deterministic prioritization and keep unvalidated profit estimates unavailable."""
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None

    leaks = _ensure_leaks(db, store)
    engine = RecommendationEngine(db, store.id, provider=FallbackLLMProvider())

    all_recs = engine.generate_all_recommendations(save_to_db=True)
    assert len(all_recs) >= 4

    for rec in all_recs:
        # Check composite score bounds
        score = float(rec.priority_score)
        assert 0.0 <= score <= 100.0

        # Priority tier alignment
        if score >= 70.0:
            assert rec.priority == "high"
        elif score >= 40.0:
            assert rec.priority == "medium"
        else:
            assert rec.priority == "low"

        # Check breakdown components
        breakdown = rec.priority_breakdown
        assert "impact_score" in breakdown
        assert "confidence_score" in breakdown
        assert "margin_stock_score" in breakdown
        assert "feasibility_score" in breakdown
        assert "weights" in breakdown
        assert breakdown["weights"]["impact"] == 0.35
        assert breakdown["weights"]["confidence"] == 0.25
        assert breakdown["weights"]["margin_stock"] == 0.20
        assert breakdown["weights"]["feasibility"] == 0.20

        # No recovery rate is measured, so COGS alone cannot support a profit estimate.
        assert rec.potential_impact_estimate is None


def test_missing_cogs_handling_does_not_fabricate(db: Session) -> None:
    """Verify that when COGS is missing, potential profit estimate is None (never invented)."""
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None

    # Pick a product and remove its unit_cost
    prod = db.query(Product).filter(Product.store_id == store.id).first()
    assert prod is not None
    prod.unit_cost = None
    db.commit()

    # Create a synthetic leak on this product
    leak = DetectedLeak(
        store_id=store.id,
        product_id=prod.id,
        leak_type="low_atc_rate",
        metric_affected="add_to_cart_rate",
        observed_value=Decimal("1.50"),
        baseline_value=Decimal("5.00"),
        sample_size=300,
        period_start=date.today() - timedelta(days=30),
        period_end=date.today(),
        severity="high",
        confidence_score=Decimal("0.95"),
        evidence_quality="strong",
        reason="Test leak missing COGS",
        status="new",
    )
    db.add(leak)
    db.commit()

    engine = RecommendationEngine(db, store.id, provider=FallbackLLMProvider())
    recs = engine.generate_recommendations_for_leak(leak.id, save_to_db=True)
    assert len(recs) >= 1

    for r in recs:
        # Crucial requirement: never fabricate profit when COGS is missing
        assert r.potential_impact_estimate is None
        assert r.priority_breakdown["cogs_provided"] is False


def test_inventory_stock_penalty_on_priority(db: Session) -> None:
    """Verify that an out-of-stock product receives a heavy stock score penalty."""
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None

    # Get two products with similar price/margin
    prods = db.query(Product).filter(Product.store_id == store.id, Product.unit_cost.isnot(None)).limit(2).all()
    p_in_stock, p_out_of_stock = prods[0], prods[1]

    # Ensure p_in_stock has high inventory
    for v in p_in_stock.variants:
        v.inventory_quantity = 100
    # Set p_out_of_stock to 0 inventory
    for v in p_out_of_stock.variants:
        v.inventory_quantity = 0
    db.commit()

    leak_in_stock = DetectedLeak(
        store_id=store.id,
        product_id=p_in_stock.id,
        leak_type="low_atc_rate",
        metric_affected="add_to_cart_rate",
        observed_value=Decimal("2.00"),
        baseline_value=Decimal("6.00"),
        sample_size=400,
        period_start=date.today() - timedelta(days=30),
        period_end=date.today(),
        severity="high",
        confidence_score=Decimal("0.90"),
        evidence_quality="strong",
        reason="Test high stock",
        status="new",
    )
    leak_out_of_stock = DetectedLeak(
        store_id=store.id,
        product_id=p_out_of_stock.id,
        leak_type="low_atc_rate",
        metric_affected="add_to_cart_rate",
        observed_value=Decimal("2.00"),
        baseline_value=Decimal("6.00"),
        sample_size=400,
        period_start=date.today() - timedelta(days=30),
        period_end=date.today(),
        severity="high",
        confidence_score=Decimal("0.90"),
        evidence_quality="strong",
        reason="Test zero stock",
        status="new",
    )
    db.add_all([leak_in_stock, leak_out_of_stock])
    db.commit()

    engine = RecommendationEngine(db, store.id, provider=FallbackLLMProvider())
    recs_in_stock = engine.generate_recommendations_for_leak(leak_in_stock.id, save_to_db=False)
    recs_out_of_stock = engine.generate_recommendations_for_leak(leak_out_of_stock.id, save_to_db=False)

    score_in = float(recs_in_stock[0].priority_score)
    score_out = float(recs_out_of_stock[0].priority_score)

    # In-stock product priority score should be notably higher than out-of-stock
    assert score_in > score_out
    assert recs_out_of_stock[0].priority_breakdown["inventory_units"] == 0
    assert recs_in_stock[0].priority_breakdown["inventory_units"] > 0


def test_recommendation_status_lifecycle_and_notes(db: Session) -> None:
    """Test merchant workflow: review, accept/reject, add notes."""
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None

    _ensure_leaks(db, store)
    recs = generate_recommendations(
        payload=RecommendationGenerateRequest(),
        store=store,
        db=db,
    )
    assert len(recs) >= 1
    target_rec = recs[0]
    assert target_rec.status == "new"

    # Accept recommendation and add merchant notes
    updated = update_recommendation_status(
        rec_id=target_rec.id,
        payload=RecommendationStatusUpdate(
            status="accepted",
            merchant_notes="Approved for upcoming sprint with the design team.",
        ),
        store=store,
        db=db,
    )
    assert updated.status == "accepted"
    assert updated.merchant_notes == "Approved for upcoming sprint with the design team."

    # Verify persistence via detail endpoint
    fetched = get_recommendation_detail(rec_id=target_rec.id, store=store, db=db)
    assert fetched.status == "accepted"
    assert fetched.merchant_notes == "Approved for upcoming sprint with the design team."


def test_cross_merchant_isolation_on_recommendations_and_diagnoses(db: Session) -> None:
    """Ensure merchants cannot read or mutate another merchant's recommendations or diagnoses."""
    seed_demo_data(db, force_reset=True)
    store_a = db.query(ConnectedStore).first()
    assert store_a is not None

    # Create Store B and Merchant B
    m_b = Merchant(
        email=f"merchant_b_{uuid.uuid4().hex[:6]}@example.com",
        password_hash="testhash",
        name="Merchant B",
        is_demo=False,
    )
    db.add(m_b)
    db.flush()

    store_b = ConnectedStore(
        merchant_id=m_b.id,
        platform="shopify",
        shop_domain=f"store-b-{uuid.uuid4().hex[:6]}.myshopify.com",
        access_token_encrypted="encrypted",
        scopes="read_products",
        is_active=True,
    )
    db.add(store_b)
    db.commit()

    # Generate recommendation and diagnosis for Store A
    leaks_a = _ensure_leaks(db, store_a)
    rec_engine = RecommendationEngine(db, store_a.id)
    recs_a = rec_engine.generate_recommendations_for_leak(leaks_a[0].id, save_to_db=True)
    diag_engine = DiagnosisEngine(db, store_a.id)
    diag_a = diag_engine.diagnose_leak(leaks_a[0].id, save_to_db=True)

    # Store B tries to view Store A's diagnosis -> 404
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc_diag:
        get_leak_diagnosis_endpoint(leak_id=leaks_a[0].id, store=store_b, db=db)
    assert exc_diag.value.status_code == 404

    # Store B tries to view Store A's recommendation -> 404
    with pytest.raises(HTTPException) as exc_rec:
        get_recommendation_detail(rec_id=recs_a[0].id, store=store_b, db=db)
    assert exc_rec.value.status_code == 404

    # Store B tries to mutate Store A's recommendation status -> 404
    with pytest.raises(HTTPException) as exc_mut:
        update_recommendation_status(
            rec_id=recs_a[0].id,
            payload=RecommendationStatusUpdate(status="rejected"),
            store=store_b,
            db=db,
        )
    assert exc_mut.value.status_code == 404


def test_repeat_evaluation_updates_existing_leaks_without_duplicates(db: Session) -> None:
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None

    first = _ensure_leaks(db, store)
    first_count = db.query(DetectedLeak).filter(DetectedLeak.store_id == store.id).count()
    second = _ensure_leaks(db, store)
    second_count = db.query(DetectedLeak).filter(DetectedLeak.store_id == store.id).count()

    assert len(second) == len(first)
    assert second_count == first_count


def test_recommendation_generation_evaluates_storewide_ga4_data(db: Session) -> None:
    from app.models.analytics import GA4Metric

    merchant = Merchant(
        email=f"ga4-merchant-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="testhash",
        is_demo=False,
    )
    db.add(merchant)
    db.flush()
    store = ConnectedStore(
        merchant_id=merchant.id,
        platform="shopify",
        shop_domain=f"ga4-store-{uuid.uuid4().hex[:8]}.myshopify.com",
        is_active=True,
    )
    db.add(store)
    db.flush()

    end_date = date.today()
    start_date = end_date - timedelta(days=30)
    db.add_all(
        [
            GA4Metric(
                store_id=store.id,
                report_date=start_date - timedelta(days=1),
                dimension_type="overall",
                sessions=100,
                product_views=100,
                add_to_carts=20,
            ),
            GA4Metric(
                store_id=store.id,
                report_date=end_date,
                dimension_type="overall",
                sessions=100,
                product_views=100,
                add_to_carts=10,
            ),
        ]
    )
    db.commit()

    generated = generate_recommendations(
        payload=RecommendationGenerateRequest(),
        store=store,
        db=db,
    )

    assert generated
    assert generated[0].product_id is None
    assert generated[0].metric_to_monitor == "add_to_cart_rate"
    assert store.last_evaluation_status == "recommendations_available"
    assert store.last_evaluation_at is not None

    generate_recommendations(
        payload=RecommendationGenerateRequest(),
        store=store,
        db=db,
    )
    assert db.query(DetectedLeak).filter(DetectedLeak.store_id == store.id).count() == 1
    assert db.query(Recommendation).filter(Recommendation.store_id == store.id).count() == 1


def test_empty_store_evaluation_persists_insufficient_data_status(db: Session) -> None:
    merchant = Merchant(
        email=f"empty-merchant-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="testhash",
        is_demo=False,
    )
    db.add(merchant)
    db.flush()
    store = ConnectedStore(
        merchant_id=merchant.id,
        platform="shopify",
        shop_domain=f"empty-store-{uuid.uuid4().hex[:8]}.myshopify.com",
        is_active=True,
    )
    db.add(store)
    db.commit()

    generated = generate_recommendations(
        payload=RecommendationGenerateRequest(),
        store=store,
        db=db,
    )

    assert generated == []
    assert store.last_evaluation_status == "insufficient_data"
    assert store.last_evaluation_at is not None


@pytest.mark.parametrize(("segment_views", "expect_gap"), [(99, False), (100, True)])
def test_device_gap_requires_minimum_segment_samples(
    db: Session,
    segment_views: int,
    expect_gap: bool,
) -> None:
    from app.models.analytics import GA4Metric

    merchant = Merchant(
        email=f"device-merchant-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="testhash",
        is_demo=False,
    )
    db.add(merchant)
    db.flush()
    store = ConnectedStore(
        merchant_id=merchant.id,
        platform="shopify",
        shop_domain=f"device-store-{uuid.uuid4().hex[:8]}.myshopify.com",
        is_active=True,
    )
    db.add(store)
    db.flush()

    report_date = date.today()
    db.add(
        GA4Metric(
            store_id=store.id,
            report_date=report_date,
            dimension_type="overall",
            product_views=segment_views * 2,
            add_to_carts=10,
        )
    )
    db.add_all(
        [
            GA4Metric(
                store_id=store.id,
                report_date=report_date,
                dimension_type="device",
                dimension_value="mobile",
                product_views=segment_views,
                purchases=1,
            ),
            GA4Metric(
                store_id=store.id,
                report_date=report_date,
                dimension_type="device",
                dimension_value="desktop",
                product_views=segment_views,
                purchases=10,
            ),
        ]
    )
    db.commit()

    leaks = LeakDetector(db, store.id).run_detection(
        report_date - timedelta(days=30),
        report_date,
        save_to_db=False,
    )
    assert any(leak.leak_type == "device_conversion_gap" for leak in leaks) is expect_gap


def test_ad_decline_keeps_platform_conversions_separate_from_shopify_orders(db: Session) -> None:
    from app.models.ads import AdPerformanceMetric
    from app.engine.cro.evidence_builder import EvidenceBuilder

    merchant = Merchant(
        email=f"ads-merchant-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="testhash",
        is_demo=False,
    )
    db.add(merchant)
    db.flush()
    store = ConnectedStore(
        merchant_id=merchant.id,
        platform="shopify",
        shop_domain=f"ads-store-{uuid.uuid4().hex[:8]}.myshopify.com",
        is_active=True,
    )
    db.add(store)
    db.flush()

    end_date = date.today()
    start_date = end_date - timedelta(days=30)
    db.add_all(
        [
            AdPerformanceMetric(
                store_id=store.id,
                provider="google_ads",
                ad_account_id="account",
                campaign_id="campaign",
                campaign_name="Campaign",
                ad_id="",
                report_date=start_date - timedelta(days=1),
                spend=Decimal("100"),
                clicks=100,
                attributed_conversions=Decimal("10"),
                attribution_window="google_ads_default",
                account_timezone="UTC",
            ),
            AdPerformanceMetric(
                store_id=store.id,
                provider="google_ads",
                ad_account_id="account",
                campaign_id="campaign",
                campaign_name="Campaign",
                ad_id="",
                report_date=end_date,
                spend=Decimal("150"),
                clicks=100,
                attributed_conversions=Decimal("5"),
                attribution_window="google_ads_default",
                account_timezone="UTC",
            ),
        ]
    )
    db.commit()

    leaks = LeakDetector(db, store.id).run_detection(start_date, end_date, save_to_db=True)
    ad_leak = next(leak for leak in leaks if leak.leak_type == "google_ads_conversion_decline")
    evidence = EvidenceBuilder(db, store.id).build_for_leak(ad_leak)
    core_evidence = next(item for item in evidence.items if item.evidence_id == "EV-LEAK-001")
    assert core_evidence.source_provider == "google_ads"
    assert "not Shopify purchases" in (core_evidence.entity_label or "")

    recommendations = RecommendationEngine(
        db, store.id, provider=FallbackLLMProvider()
    ).generate_recommendations_for_leak(ad_leak.id, save_to_db=True)
    assert recommendations[0].cro_category == "paid_acquisition"
    assert recommendations[0].potential_impact_estimate is None


def test_gemini_consent_is_checked_each_generation(db: Session) -> None:
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None
    leak = _ensure_leaks(db, store)[0]
    merchant = db.get(Merchant, store.merchant_id)
    assert merchant is not None

    class TrackingGemini:
        model = "configured-test-model"
        calls = 0

        @property
        def provider_name(self) -> str:
            return "gemini"

        def generate_recommendations(self, context):
            self.calls += 1
            return FallbackLLMProvider().generate_recommendations(context)

    provider = TrackingGemini()
    merchant.ai_data_consent = False
    db.commit()
    RecommendationEngine(db, store.id, provider=provider).generate_recommendations_for_leak(
        leak.id, save_to_db=False
    )
    assert provider.calls == 0

    merchant.ai_data_consent = True
    db.commit()
    RecommendationEngine(db, store.id, provider=provider).generate_recommendations_for_leak(
        leak.id, save_to_db=False, force_refresh=True
    )
    assert provider.calls == 1

    merchant.ai_data_consent = False
    db.commit()
    RecommendationEngine(db, store.id, provider=provider).generate_recommendations_for_leak(
        leak.id, save_to_db=False, force_refresh=True
    )
    assert provider.calls == 1
