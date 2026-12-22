"""Recommendations API for FunnelLeak AI.

Provides prioritized CRO recommendations with multi-factor scoring breakdowns,
profit impact estimates, and merchant approval workflows.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import uuid
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import get_current_merchant, get_current_store
from app.config import get_settings
from app.database import get_db
from app.engine.analytics_engine import AnalyticsEngine
from app.engine.leak_detector import LeakDetectionConfig, LeakDetector
from app.engine.recommendation_engine import RecommendationEngine
from app.llm.providers.gemini_provider import GeminiLLMProvider
from app.models.leak import Recommendation
from app.models.merchant import Merchant
from app.models.product import Product
from app.models.store import ConnectedStore
from app.schemas.recommendations import (
    AIConsentResponse,
    AIConsentUpdateRequest,
    RecommendationGenerateRequest,
    RecommendationEvaluationStatusResponse,
    RecommendationResponse,
    RecommendationStatusUpdate,
)

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


def _gemini_enabled() -> bool:
    return (
        get_settings().LLM_PROVIDER.strip().lower() == "gemini"
        and GeminiLLMProvider().is_available()
    )


@router.get("/consent", response_model=AIConsentResponse)
def get_ai_consent(
    merchant: Merchant = Depends(get_current_merchant),
) -> AIConsentResponse:
    """Return merchant's AI data processing consent status."""
    return AIConsentResponse(
        ai_data_consent=bool(merchant.ai_data_consent),
        ai_consent_updated_at=merchant.ai_consent_updated_at,
        gemini_enabled=_gemini_enabled(),
    )


@router.put("/consent", response_model=AIConsentResponse)
def update_ai_consent(
    payload: AIConsentUpdateRequest,
    merchant: Merchant = Depends(get_current_merchant),
    db: Session = Depends(get_db),
) -> AIConsentResponse:
    """Update merchant consent for sending aggregated anonymized metrics to Gemini."""
    merchant.ai_data_consent = payload.ai_data_consent
    merchant.ai_consent_updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(merchant)
    return AIConsentResponse(
        ai_data_consent=bool(merchant.ai_data_consent),
        ai_consent_updated_at=merchant.ai_consent_updated_at,
        gemini_enabled=_gemini_enabled(),
    )


@router.get(
    "/evaluation-status",
    response_model=RecommendationEvaluationStatusResponse,
)
def get_evaluation_status(
    store: ConnectedStore = Depends(get_current_store),
) -> RecommendationEvaluationStatusResponse:
    """Return whether this store has completed a recommendation evaluation."""
    return RecommendationEvaluationStatusResponse(
        status=store.last_evaluation_status or "not_run",
        evaluated_at=store.last_evaluation_at,
    )


@router.get("", response_model=List[RecommendationResponse])
def list_recommendations(
    priority: Annotated[Optional[str], Query(description="high|medium|low")] = None,
    rec_status: Annotated[Optional[str], Query(alias="status", description="new|accepted|rejected|in_progress|completed")] = None,
    stage: Annotated[Optional[str], Query(description="product_page|cart|checkout|post_purchase")] = None,
    cro_category: Annotated[Optional[str], Query(description="product_page|cart|checkout|paid_acquisition|profitability")] = None,
    product_id: Annotated[Optional[uuid.UUID], Query()] = None,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> List[RecommendationResponse]:
    """List prioritized CRO recommendations for the authenticated store."""
    query = (
        select(Recommendation, Product)
        .outerjoin(Product, Product.id == Recommendation.product_id)
        .where(Recommendation.store_id == store.id)
    )

    if priority:
        query = query.where(Recommendation.priority == priority.lower())
    if rec_status:
        query = query.where(Recommendation.status == rec_status.lower())
    if stage:
        query = query.where(Recommendation.target_stage == stage.lower())
    if cro_category:
        query = query.where(Recommendation.cro_category == cro_category.lower())
    if product_id:
        query = query.where(Recommendation.product_id == product_id)

    query = query.order_by(Recommendation.priority_score.desc().nullslast(), Recommendation.created_at.desc())
    rows = db.execute(query).all()

    responses = []
    for rec, prod in rows:
        responses.append(
            RecommendationResponse(
                id=rec.id,
                store_id=rec.store_id,
                leak_id=rec.leak_id,
                product_id=rec.product_id,
                product_title=prod.title if prod else None,
                product_price=prod.price if prod else None,
                product_cost=prod.unit_cost if prod else None,
                title=rec.title,
                target_stage=rec.target_stage,
                expected_direction=rec.expected_direction,
                detected_problem=rec.detected_problem,
                supporting_evidence=rec.supporting_evidence,
                suggested_action=rec.suggested_action,
                business_reason=rec.business_reason,
                potential_impact_estimate=rec.potential_impact_estimate,
                implementation_effort=rec.implementation_effort,
                confidence_level=rec.confidence_level,
                priority_score=rec.priority_score,
                priority_breakdown=rec.priority_breakdown,
                risks_or_prerequisites=rec.risks_or_prerequisites,
                priority=rec.priority,
                metric_to_monitor=rec.metric_to_monitor,
                status=rec.status,
                merchant_notes=rec.merchant_notes,
                cro_category=rec.cro_category,
                evidence_hash=rec.evidence_hash,
                model_name=rec.model_name,
                prompt_version=rec.prompt_version,
                experiment_spec=rec.experiment_spec,
                evidence_refs=rec.evidence_refs,
                created_at=rec.created_at,
            )
        )
    return responses


@router.get("/{rec_id}", response_model=RecommendationResponse)
def get_recommendation_detail(
    rec_id: uuid.UUID,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> RecommendationResponse:
    """Retrieve details and transparent scoring breakdown for a single recommendation."""
    row = db.execute(
        select(Recommendation, Product)
        .outerjoin(Product, Product.id == Recommendation.product_id)
        .where(Recommendation.id == rec_id, Recommendation.store_id == store.id)
    ).first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recommendation not found in this store",
        )

    rec, prod = row
    return RecommendationResponse(
        id=rec.id,
        store_id=rec.store_id,
        leak_id=rec.leak_id,
        product_id=rec.product_id,
        product_title=prod.title if prod else None,
        product_price=prod.price if prod else None,
        product_cost=prod.unit_cost if prod else None,
        title=rec.title,
        target_stage=rec.target_stage,
        expected_direction=rec.expected_direction,
        detected_problem=rec.detected_problem,
        supporting_evidence=rec.supporting_evidence,
        suggested_action=rec.suggested_action,
        business_reason=rec.business_reason,
        potential_impact_estimate=rec.potential_impact_estimate,
        implementation_effort=rec.implementation_effort,
        confidence_level=rec.confidence_level,
        priority_score=rec.priority_score,
        priority_breakdown=rec.priority_breakdown,
        risks_or_prerequisites=rec.risks_or_prerequisites,
        priority=rec.priority,
        metric_to_monitor=rec.metric_to_monitor,
        status=rec.status,
        merchant_notes=rec.merchant_notes,
        cro_category=rec.cro_category,
        evidence_hash=rec.evidence_hash,
        model_name=rec.model_name,
        prompt_version=rec.prompt_version,
        experiment_spec=rec.experiment_spec,
        evidence_refs=rec.evidence_refs,
        created_at=rec.created_at,
    )


@router.post("/generate", response_model=List[RecommendationResponse])
def generate_recommendations(
    payload: RecommendationGenerateRequest,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> List[RecommendationResponse]:
    """Evaluate recent store data, then generate recommendations for detected leaks."""
    if not payload.leak_id:
        end_date = date.today()
        start_date = end_date - timedelta(days=payload.days)
        detected = LeakDetector(
            db,
            store.id,
            config=LeakDetectionConfig(min_sample_views=50),
        ).run_detection(start_date, end_date, save_to_db=True)

    engine = RecommendationEngine(db, store.id)
    if payload.leak_id:
        generated = engine.generate_recommendations_for_leak(
            payload.leak_id, save_to_db=True, force_refresh=payload.force_refresh
        )
    else:
        generated = engine.generate_all_recommendations(
            save_to_db=True,
            force_refresh=payload.force_refresh,
        )
        product_rows = AnalyticsEngine(db, store.id).compute_product_metrics_table(
            start_date, end_date
        )
        has_sufficient_traffic = any(
            row["views"] >= 50 for row in product_rows
        )
        if not has_sufficient_traffic:
            funnel = AnalyticsEngine(db, store.id).compute_funnel_breakdown(
                start_date, end_date
            )
            has_sufficient_traffic = any(
                stage.stage == "Product Views"
                and stage.available
                and stage.count >= 50
                for stage in funnel.stages
            )

        store.last_evaluation_at = datetime.now(timezone.utc)
        store.last_evaluation_status = (
            "recommendations_available"
            if generated
            else "no_recommendations"
            if detected
            else "no_leaks"
            if has_sufficient_traffic
            else "insufficient_data"
        )
        db.commit()
        db.refresh(store)

    return list_recommendations(
        priority=None,
        rec_status=None,
        stage=None,
        product_id=None,
        store=store,
        db=db,
    )


@router.patch("/{rec_id}/status", response_model=RecommendationResponse)
def update_recommendation_status(
    rec_id: uuid.UUID,
    payload: RecommendationStatusUpdate,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> RecommendationResponse:
    """Update recommendation workflow status (accept, reject, in progress, complete)."""
    rec = db.execute(
        select(Recommendation).where(
            Recommendation.id == rec_id,
            Recommendation.store_id == store.id,
        )
    ).scalar_one_or_none()

    if not rec:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recommendation not found in this store",
        )

    # Normalize status: accept/approved/accepted -> accepted
    raw_status = payload.status.lower().strip()
    status_map = {
        "accept": "accepted",
        "approved": "accepted",
        "approve": "accepted",
        "reject": "rejected",
        "rejected": "rejected",
        "new": "new",
        "pending": "new",
        "in_progress": "in_progress",
        "implemented": "implemented",
        "experiment_running": "experiment_running",
        "completed": "completed",
        "archived": "archived",
    }
    normalized_status = status_map.get(raw_status, raw_status)
    if normalized_status not in {
        "new",
        "accepted",
        "rejected",
        "in_progress",
        "implemented",
        "experiment_running",
        "completed",
        "archived",
    }:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unsupported recommendation status",
        )

    rec.status = normalized_status
    if payload.merchant_notes is not None:
        rec.merchant_notes = payload.merchant_notes

    db.commit()
    db.refresh(rec)

    prod = None
    if rec.product_id:
        prod = db.execute(select(Product).where(Product.id == rec.product_id)).scalar_one_or_none()

    return RecommendationResponse(
        id=rec.id,
        store_id=rec.store_id,
        leak_id=rec.leak_id,
        product_id=rec.product_id,
        product_title=prod.title if prod else None,
        product_price=prod.price if prod else None,
        product_cost=prod.unit_cost if prod else None,
        title=rec.title,
        target_stage=rec.target_stage,
        expected_direction=rec.expected_direction,
        detected_problem=rec.detected_problem,
        supporting_evidence=rec.supporting_evidence,
        suggested_action=rec.suggested_action,
        business_reason=rec.business_reason,
        potential_impact_estimate=rec.potential_impact_estimate,
        implementation_effort=rec.implementation_effort,
        confidence_level=rec.confidence_level,
        priority_score=rec.priority_score,
        priority_breakdown=rec.priority_breakdown,
        risks_or_prerequisites=rec.risks_or_prerequisites,
        priority=rec.priority,
        metric_to_monitor=rec.metric_to_monitor,
        status=rec.status,
        merchant_notes=rec.merchant_notes,
        cro_category=rec.cro_category,
        evidence_hash=rec.evidence_hash,
        model_name=rec.model_name,
        prompt_version=rec.prompt_version,
        experiment_spec=rec.experiment_spec,
        evidence_refs=rec.evidence_refs,
        created_at=rec.created_at,
    )
