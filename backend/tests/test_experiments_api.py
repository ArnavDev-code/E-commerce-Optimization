from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.experiments import (
    create_experiment,
    list_experiments,
    record_experiment_result,
    update_experiment_status,
)
from app.demo.seed_data import seed_demo_data
from app.engine.leak_detector import LeakDetector
from app.engine.recommendation_engine import RecommendationEngine
from app.models.leak import Recommendation
from app.models.merchant import Merchant
from app.models.store import ConnectedStore
from app.llm.providers.fallback import FallbackLLMProvider
from app.schemas.experiments import (
    ExperimentCreateRequest,
    ExperimentResultCreateRequest,
    ExperimentStatusUpdate,
)


def _accepted_recommendation(db: Session) -> tuple[ConnectedStore, Recommendation]:
    seed_demo_data(db, force_reset=True)
    store = db.query(ConnectedStore).first()
    assert store is not None
    leaks = LeakDetector(db, store.id).run_detection(
        date.today() - timedelta(days=30),
        date.today(),
        save_to_db=True,
    )
    assert leaks
    recommendations = RecommendationEngine(
        db, store.id, provider=FallbackLLMProvider()
    ).generate_recommendations_for_leak(
        leaks[0].id,
        save_to_db=True,
    )
    assert recommendations
    recommendations[0].status = "accepted"
    db.commit()
    return store, recommendations[0]


def test_experiment_start_result_and_completion_are_persisted(db: Session) -> None:
    store, recommendation = _accepted_recommendation(db)
    experiment = create_experiment(
        ExperimentCreateRequest(recommendation_id=recommendation.id),
        store,
        db,
    )
    assert experiment.status == "running"
    assert experiment.experiment_type == "before_after"

    result = record_experiment_result(
        experiment.id,
        ExperimentResultCreateRequest(
            metric_name="add_to_cart_rate",
            control_value=Decimal("0"),
            treatment_value=Decimal("2.5"),
            control_sample_size=100,
            treatment_sample_size=110,
            merchant_conclusion="Treatment was measured after deployment.",
        ),
        store,
        db,
    )
    assert result.absolute_change == Decimal("2.5000")
    assert result.relative_change_pct is None
    assert result.is_statistically_significant is None

    completed = update_experiment_status(
        experiment.id,
        ExperimentStatusUpdate(status="completed"),
        store,
        db,
    )
    assert completed.status == "completed"
    assert completed.results[0].merchant_conclusion == "Treatment was measured after deployment."
    assert recommendation.status == "completed"


def test_experiment_endpoints_enforce_store_isolation(db: Session) -> None:
    store, recommendation = _accepted_recommendation(db)
    experiment = create_experiment(
        ExperimentCreateRequest(recommendation_id=recommendation.id),
        store,
        db,
    )

    other_merchant = Merchant(
        email=f"other-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="testhash",
        is_demo=False,
    )
    db.add(other_merchant)
    db.flush()
    other_store = ConnectedStore(
        merchant_id=other_merchant.id,
        platform="shopify",
        shop_domain=f"other-{uuid.uuid4().hex[:8]}.myshopify.com",
        is_active=True,
    )
    db.add(other_store)
    db.commit()

    assert list_experiments(other_store, db) == []
    with pytest.raises(HTTPException) as exc:
        update_experiment_status(
            experiment.id,
            ExperimentStatusUpdate(status="completed"),
            other_store,
            db,
        )
    assert exc.value.status_code == 404


def test_experiment_requires_accepted_recommendation(db: Session) -> None:
    store, recommendation = _accepted_recommendation(db)
    recommendation.status = "new"
    db.commit()

    with pytest.raises(HTTPException) as exc:
        create_experiment(
            ExperimentCreateRequest(recommendation_id=recommendation.id),
            store,
            db,
        )
    assert exc.value.status_code == 409
