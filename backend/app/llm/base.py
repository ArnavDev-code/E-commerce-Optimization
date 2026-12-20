"""LLM Provider abstraction and structured diagnosis/recommendation contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class ConfirmedObservation(BaseModel):
    """Fact verified directly from store analytics or database records."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    metric: str = Field(min_length=1, max_length=100)
    observed_value: str = Field(min_length=1, max_length=500)
    baseline_value: str = Field(min_length=1, max_length=500)
    sample_size: int = Field(ge=0)
    context: str = ""


class HypothesisExplanation(BaseModel):
    """Potential reason requiring merchant validation; strictly distinguished from facts."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    hypothesis: str = Field(min_length=1, max_length=2000)
    supporting_signals: List[str] = Field(default_factory=list)
    likelihood: Literal["high", "medium", "low"] = "medium"


class DiagnosisOutput(BaseModel):
    """Structured output returned by diagnosis engine / LLM provider."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    issue_summary: str = Field(min_length=1, max_length=4000)
    observations: List[ConfirmedObservation] = Field(default_factory=list)
    hypotheses: List[HypothesisExplanation] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    recommended_investigation: List[str] = Field(default_factory=list)
    recommended_actions: List[str] = Field(default_factory=list)
    confidence_level: Literal["high", "medium", "low"] = "medium"


class RecommendationItem(BaseModel):
    """Structured CRO recommendation produced by recommendation engine / LLM."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=255)
    cro_category: Literal[
        "product_page", "cart", "checkout", "paid_acquisition", "profitability"
    ] = "product_page"
    target_stage: Literal[
        "product_page", "cart", "checkout", "post_purchase", "paid_acquisition"
    ] = "product_page"
    expected_direction: Literal["increase", "decrease"] = "increase"
    detected_problem: str = Field(min_length=1, max_length=4000)
    verified_observations: List[str] = Field(default_factory=list)
    potential_explanations: List[str] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)
    suggested_action: str = Field(min_length=1, max_length=4000)
    business_reason: str = Field(min_length=1, max_length=4000)
    why_it_helps: str = ""
    implementation_steps: List[str] = Field(default_factory=list)
    control_experience: str = ""
    treatment_experience: str = ""
    secondary_kpis: List[str] = Field(default_factory=list)
    measurement_guidance: str = ""
    implementation_effort: Literal["low", "medium", "high"] = "medium"
    confidence_level: Literal["high", "medium", "low"] = "medium"
    confidence_explanation: str = ""
    risks_or_prerequisites: List[str] = Field(default_factory=list)
    missing_data: List[str] = Field(default_factory=list)
    metric_to_monitor: str = Field(min_length=1, max_length=100)


class BaseLLMProvider(ABC):
    """Abstract interface for LLM diagnosis and recommendation generation."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Name of the provider (e.g. 'fallback', 'openai', 'gemini')."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Check if provider credentials and network prerequisites are configured."""
        pass

    @abstractmethod
    def diagnose_leak(self, context: Dict[str, Any]) -> DiagnosisOutput:
        """Generate structured diagnosis distinguishing verified facts from hypotheses."""
        pass

    @abstractmethod
    def generate_recommendations(self, context: Dict[str, Any]) -> List[RecommendationItem]:
        """Generate prioritized CRO recommendations tailored to context."""
        pass
