"""Merchant-scoped CRO experiment tracking endpoints."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import get_current_store
from app.database import get_db
from app.models.experiment import Experiment, ExperimentResult
from app.models.leak import Recommendation
from app.models.store import ConnectedStore
from app.schemas.experiments import (
    ExperimentCreateRequest,
    ExperimentResponse,
    ExperimentResultCreateRequest,
    ExperimentResultResponse,
    ExperimentStatusUpdate,
)

router = APIRouter(prefix="/experiments", tags=["CRO Experiments"])


def _response(experiment: Experiment) -> ExperimentResponse:
    return ExperimentResponse(
        id=experiment.id,
        store_id=experiment.store_id,
        recommendation_id=experiment.recommendation_id,
        product_id=experiment.product_id,
        name=experiment.name,
        experiment_type=experiment.experiment_type,
        hypothesis=experiment.hypothesis,
        control_description=experiment.control_description,
        treatment_description=experiment.treatment_description,
        change_made=experiment.change_made,
        status=experiment.status,
        start_date=experiment.start_date,
        end_date=experiment.end_date,
        metric_to_track=experiment.metric_to_track,
        created_at=experiment.created_at,
        results=[
            ExperimentResultResponse.model_validate(result)
            for result in sorted(experiment.results, key=lambda item: item.recorded_at)
        ],
    )


@router.get("", response_model=List[ExperimentResponse])
def list_experiments(
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> List[ExperimentResponse]:
    experiments = db.execute(
        select(Experiment)
        .where(Experiment.store_id == store.id)
        .order_by(Experiment.created_at.desc())
    ).scalars().all()
    return [_response(experiment) for experiment in experiments]


@router.post("", response_model=ExperimentResponse, status_code=status.HTTP_201_CREATED)
def create_experiment(
    payload: ExperimentCreateRequest,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> ExperimentResponse:
    recommendation = db.execute(
        select(Recommendation).where(
            Recommendation.id == payload.recommendation_id,
            Recommendation.store_id == store.id,
        )
    ).scalar_one_or_none()
    if recommendation is None:
        raise HTTPException(status_code=404, detail="Recommendation not found in this store")
    if recommendation.status not in {"accepted", "in_progress"}:
        raise HTTPException(
            status_code=409,
            detail="Accept the recommendation before starting an experiment",
        )

    active_experiment = db.execute(
        select(Experiment.id).where(
            Experiment.store_id == store.id,
            Experiment.recommendation_id == recommendation.id,
            Experiment.status.in_(("draft", "running")),
        )
    ).scalar_one_or_none()
    if active_experiment:
        raise HTTPException(
            status_code=409,
            detail="An active experiment already exists for this recommendation",
        )

    spec = recommendation.experiment_spec or {}
    experiment = Experiment(
        store_id=store.id,
        recommendation_id=recommendation.id,
        product_id=recommendation.product_id,
        name=recommendation.title,
        experiment_type=payload.experiment_type,
        hypothesis=payload.hypothesis
        or (
            f"If this change is made, {recommendation.metric_to_monitor} may improve; "
            "measure the result before drawing a conclusion."
        ),
        control_description=payload.control_description
        or spec.get("control_experience")
        or "Current storefront experience",
        treatment_description=payload.treatment_description
        or spec.get("treatment_experience")
        or recommendation.suggested_action,
        change_made=recommendation.suggested_action,
        status="running",
        start_date=date.today(),
        metric_to_track=payload.metric_to_track or recommendation.metric_to_monitor,
    )
    recommendation.status = "experiment_running"
    db.add(experiment)
    db.commit()
    db.refresh(experiment)
    return _response(experiment)


@router.patch("/{experiment_id}", response_model=ExperimentResponse)
def update_experiment_status(
    experiment_id: uuid.UUID,
    payload: ExperimentStatusUpdate,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> ExperimentResponse:
    experiment = db.execute(
        select(Experiment).where(
            Experiment.id == experiment_id,
            Experiment.store_id == store.id,
        )
    ).scalar_one_or_none()
    if experiment is None:
        raise HTTPException(status_code=404, detail="Experiment not found in this store")
    if experiment.status not in {"draft", "running"}:
        raise HTTPException(status_code=409, detail="This experiment is already closed")

    experiment.status = payload.status
    if payload.status == "running" and experiment.start_date is None:
        experiment.start_date = date.today()
    if payload.status in {"completed", "cancelled"}:
        experiment.end_date = date.today()
    if experiment.recommendation_id:
        recommendation = db.execute(
            select(Recommendation).where(
                Recommendation.id == experiment.recommendation_id,
                Recommendation.store_id == store.id,
            )
        ).scalar_one_or_none()
        if recommendation:
            recommendation.status = (
                "completed" if payload.status == "completed" else "in_progress"
            )

    db.commit()
    db.refresh(experiment)
    return _response(experiment)


@router.post(
    "/{experiment_id}/results",
    response_model=ExperimentResultResponse,
    status_code=status.HTTP_201_CREATED,
)
def record_experiment_result(
    experiment_id: uuid.UUID,
    payload: ExperimentResultCreateRequest,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> ExperimentResultResponse:
    experiment = db.execute(
        select(Experiment).where(
            Experiment.id == experiment_id,
            Experiment.store_id == store.id,
        )
    ).scalar_one_or_none()
    if experiment is None:
        raise HTTPException(status_code=404, detail="Experiment not found in this store")
    if experiment.status not in {"running", "completed"}:
        raise HTTPException(status_code=409, detail="Results can only be recorded for an active or completed experiment")

    absolute_change = payload.treatment_value - payload.control_value
    relative_change_pct = (
        (absolute_change / payload.control_value) * Decimal("100")
        if payload.control_value != 0
        else None
    )
    if relative_change_pct is not None and abs(relative_change_pct) > Decimal("9999.9999"):
        raise HTTPException(
            status_code=422,
            detail="Relative change exceeds the supported numeric range",
        )
    result = ExperimentResult(
        experiment_id=experiment.id,
        metric_name=payload.metric_name,
        control_value=payload.control_value,
        treatment_value=payload.treatment_value,
        absolute_change=absolute_change,
        relative_change_pct=relative_change_pct,
        control_sample_size=payload.control_sample_size,
        treatment_sample_size=payload.treatment_sample_size,
        is_statistically_significant=None,
        p_value=None,
        merchant_conclusion=payload.merchant_conclusion,
    )
    db.add(result)
    db.commit()
    db.refresh(result)
    return ExperimentResultResponse.model_validate(result)
