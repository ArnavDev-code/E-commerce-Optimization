"""CRO experiment API schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ExperimentCreateRequest(BaseModel):
    recommendation_id: uuid.UUID
    experiment_type: Literal["before_after", "ab_test"] = "before_after"
    hypothesis: Optional[str] = Field(default=None, max_length=4000)
    control_description: Optional[str] = Field(default=None, max_length=4000)
    treatment_description: Optional[str] = Field(default=None, max_length=4000)
    metric_to_track: Optional[str] = Field(default=None, max_length=100)


class ExperimentStatusUpdate(BaseModel):
    status: Literal["running", "completed", "cancelled"]


class ExperimentResultCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    metric_name: str = Field(min_length=1, max_length=100)
    control_value: Decimal = Field(ge=0, max_digits=12, decimal_places=4, allow_inf_nan=False)
    treatment_value: Decimal = Field(ge=0, max_digits=12, decimal_places=4, allow_inf_nan=False)
    control_sample_size: int = Field(ge=0, le=2_147_483_647)
    treatment_sample_size: int = Field(ge=0, le=2_147_483_647)
    merchant_conclusion: Optional[str] = Field(default=None, max_length=4000)


class ExperimentResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    experiment_id: uuid.UUID
    metric_name: str
    control_value: Decimal
    treatment_value: Decimal
    absolute_change: Decimal
    relative_change_pct: Optional[Decimal] = None
    control_sample_size: int
    treatment_sample_size: int
    is_statistically_significant: Optional[bool] = None
    p_value: Optional[Decimal] = None
    merchant_conclusion: Optional[str] = None
    recorded_at: datetime


class ExperimentResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    recommendation_id: Optional[uuid.UUID] = None
    product_id: Optional[uuid.UUID] = None
    name: str
    experiment_type: str
    hypothesis: Optional[str] = None
    control_description: Optional[str] = None
    treatment_description: Optional[str] = None
    change_made: Optional[str] = None
    status: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    metric_to_track: Optional[str] = None
    created_at: datetime
    results: list[ExperimentResultResponse] = Field(default_factory=list)
