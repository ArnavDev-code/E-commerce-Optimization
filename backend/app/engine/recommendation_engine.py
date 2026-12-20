"""Prioritized Recommendation Engine for FunnelLeak AI.

Generates actionable CRO recommendations, prioritizes them using a transparent
multi-factor scoring model (Impact, Confidence, Margin/Stock, Feasibility),
and computes defensible profit lift without fabricating metrics.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.cro.evidence_builder import EvidenceBuilder
from app.llm.base import BaseLLMProvider, RecommendationItem
from app.llm.provider_factory import get_llm_provider
from app.llm.providers.fallback import FallbackLLMProvider
from app.llm.providers.gemini_provider import PROMPT_VERSION
from app.models.leak import DetectedLeak, Recommendation
from app.models.merchant import Merchant
from app.models.product import Product
from app.models.store import ConnectedStore


MAX_AI_LEAKS = 8


class RecommendationEngine:
    """Orchestrates recommendation generation and transparent multi-factor prioritization."""

    def __init__(
        self,
        db: Session,
        store_id: uuid.UUID,
        provider: Optional[BaseLLMProvider] = None,
    ):
        self.db = db
        self.store_id = store_id
        self.provider = provider or get_llm_provider()

    def _has_ai_consent(self) -> bool:
        row = self.db.execute(
            select(Merchant.ai_data_consent)
            .join(ConnectedStore, ConnectedStore.merchant_id == Merchant.id)
            .where(ConnectedStore.id == self.store_id)
        ).scalar_one_or_none()
        return bool(row)

    def generate_recommendations_for_leak(
        self,
        leak_id: uuid.UUID,
        save_to_db: bool = True,
        force_refresh: bool = False,
    ) -> List[Recommendation]:
        """Generate and score recommendations for a single detected leak."""
        stmt = (
            select(DetectedLeak)
            .where(
                DetectedLeak.id == leak_id,
                DetectedLeak.store_id == self.store_id,
            )
        )
        leak = self.db.execute(stmt).scalar_one_or_none()
        if not leak:
            raise ValueError(f"Leak {leak_id} not found for store {self.store_id}")

        evidence_pkg = EvidenceBuilder(self.db, self.store_id).build_for_leak(leak)
        effective_provider = self.provider
        if effective_provider.provider_name == "gemini" and not self._has_ai_consent():
            effective_provider = FallbackLLMProvider()
        model_name = getattr(effective_provider, "model", effective_provider.provider_name)

        if not force_refresh:
            cached = self.db.execute(
                select(Recommendation).where(
                    Recommendation.store_id == self.store_id,
                    Recommendation.leak_id == leak.id,
                    Recommendation.evidence_hash == evidence_pkg.evidence_hash,
                    Recommendation.prompt_version == PROMPT_VERSION,
                    Recommendation.model_name == model_name,
                )
            ).scalars().all()
            if cached:
                return list(cached)

        product: Optional[Product] = None
        total_inventory: Optional[int] = None
        margin_pct: Optional[float] = None
        unit_margin: Optional[float] = None

        if leak.product_id:
            prod_stmt = (
                select(Product)
                .where(
                    Product.id == leak.product_id,
                    Product.store_id == self.store_id,
                )
            )
            product = self.db.execute(prod_stmt).scalar_one_or_none()
            if product:
                if product.variants:
                    total_inventory = sum(v.inventory_quantity for v in product.variants)
                if product.price and product.unit_cost:
                    unit_margin = float(product.price - product.unit_cost)
                    if product.price > 0:
                        margin_pct = round((unit_margin / float(product.price)) * 100, 1)

        context: Dict[str, Any] = {
            "leak_id": str(leak.id),
            "leak_type": leak.leak_type,
            "metric_affected": leak.metric_affected,
            "observed_value": float(leak.observed_value),
            "baseline_value": float(leak.baseline_value),
            "sample_size": leak.sample_size,
            "severity": leak.severity,
            "evidence_quality": leak.evidence_quality,
            "affected_scope": (
                "product"
                if product
                else "ads"
                if "ads" in leak.leak_type
                else "store"
            ),
            "reason": leak.reason,
            "product_title": product.title if product else "Storefront Funnel",
            "price": float(product.price) if product and product.price else None,
            "unit_cost": float(product.unit_cost) if product and product.unit_cost else None,
            "margin_pct": margin_pct,
            "inventory_quantity": total_inventory,
            "evidence_package": evidence_pkg.model_dump(),
        }

        # Generate recommendation candidates via effective LLM provider or fallback
        candidates: List[RecommendationItem] = effective_provider.generate_recommendations(context)

        persisted: List[Recommendation] = []
        for cand in candidates:
            # 1. Multi-factor prioritization scoring
            score_data = self._calculate_priority_score(
                leak=leak,
                candidate=cand,
                margin_pct=margin_pct,
                inventory=total_inventory,
            )
            confidence_score = score_data["confidence_score"]
            cand.confidence_level = (
                "high" if confidence_score >= 80 else "medium" if confidence_score >= 60 else "low"
            )
            evidence_by_id = {item.evidence_id: item for item in evidence_pkg.items}
            valid_refs = [
                ref for ref in cand.evidence_refs if ref in evidence_by_id
            ]
            if not valid_refs and "EV-LEAK-001" in evidence_by_id:
                valid_refs = ["EV-LEAK-001"]
            cand.evidence_refs = valid_refs
            cand.verified_observations = [
                (
                    f"{evidence_by_id[ref].metric_name}: "
                    f"{evidence_by_id[ref].observed_value}; "
                    f"baseline {evidence_by_id[ref].baseline_value or 'unavailable'} "
                    f"(source: {evidence_by_id[ref].source_provider}; evidence: {ref})"
                )
                for ref in valid_refs
            ]

            # 3. Check for existing recommendation to avoid duplicate clutter
            existing_stmt = (
                select(Recommendation)
                .where(
                    Recommendation.store_id == self.store_id,
                    Recommendation.leak_id == leak.id,
                    Recommendation.title == cand.title,
                )
            )
            existing = self.db.execute(existing_stmt).scalar_one_or_none()

            exp_spec = {
                "control_experience": cand.control_experience,
                "treatment_experience": cand.treatment_experience,
                "implementation_steps": cand.implementation_steps,
                "secondary_kpis": cand.secondary_kpis,
                "measurement_guidance": cand.measurement_guidance,
                "why_it_helps": cand.why_it_helps,
                "verified_observations": cand.verified_observations,
                "potential_explanations": cand.potential_explanations,
                "missing_data": cand.missing_data,
                "confidence_explanation": cand.confidence_explanation,
            }
            ev_refs = cand.evidence_refs
            cro_cat = cand.cro_category or evidence_pkg.cro_category

            if existing:
                # Update scores and details while preserving merchant status
                existing.target_stage = cand.target_stage
                existing.expected_direction = cand.expected_direction
                existing.detected_problem = cand.detected_problem
                existing.supporting_evidence = {
                    "observed": float(leak.observed_value),
                    "baseline": float(leak.baseline_value),
                    "sample_size": leak.sample_size,
                    "evidence_quality": leak.evidence_quality,
                    "evidence_items": [i.model_dump() for i in evidence_pkg.items],
                }
                existing.suggested_action = cand.suggested_action
                existing.business_reason = cand.business_reason
                existing.potential_impact_estimate = None
                existing.implementation_effort = cand.implementation_effort
                existing.confidence_level = cand.confidence_level
                existing.priority_score = Decimal(str(score_data["composite_score"]))
                existing.priority_breakdown = score_data
                existing.risks_or_prerequisites = cand.risks_or_prerequisites
                existing.priority = score_data["priority_tier"]
                existing.metric_to_monitor = cand.metric_to_monitor
                existing.cro_category = cro_cat
                existing.evidence_hash = evidence_pkg.evidence_hash
                existing.model_name = model_name
                existing.prompt_version = PROMPT_VERSION
                existing.experiment_spec = exp_spec
                existing.evidence_refs = ev_refs
                persisted.append(existing)
            else:
                new_rec = Recommendation(
                    store_id=self.store_id,
                    leak_id=leak.id,
                    product_id=leak.product_id,
                    title=cand.title,
                    target_stage=cand.target_stage,
                    expected_direction=cand.expected_direction,
                    detected_problem=cand.detected_problem,
                    supporting_evidence={
                        "observed": float(leak.observed_value),
                        "baseline": float(leak.baseline_value),
                        "sample_size": leak.sample_size,
                        "evidence_quality": leak.evidence_quality,
                        "evidence_items": [i.model_dump() for i in evidence_pkg.items],
                    },
                    suggested_action=cand.suggested_action,
                    business_reason=cand.business_reason,
                    potential_impact_estimate=None,
                    implementation_effort=cand.implementation_effort,
                    confidence_level=cand.confidence_level,
                    priority_score=Decimal(str(score_data["composite_score"])),
                    priority_breakdown=score_data,
                    risks_or_prerequisites=cand.risks_or_prerequisites,
                    priority=score_data["priority_tier"],
                    metric_to_monitor=cand.metric_to_monitor,
                    cro_category=cro_cat,
                    evidence_hash=evidence_pkg.evidence_hash,
                    model_name=model_name,
                    prompt_version=PROMPT_VERSION,
                    experiment_spec=exp_spec,
                    evidence_refs=ev_refs,
                    status="new",
                )
                if save_to_db:
                    self.db.add(new_rec)
                persisted.append(new_rec)

        if save_to_db and persisted:
            # Retire untouched suggestions that this newer evaluation replaced.
            titles = [rec.title for rec in persisted]
            for stale in self.db.execute(
                select(Recommendation).where(
                    Recommendation.store_id == self.store_id,
                    Recommendation.leak_id == leak.id,
                    Recommendation.status == "new",
                    Recommendation.title.not_in(titles),
                )
            ).scalars():
                stale.status = "archived"
            self.db.commit()
            for r in persisted:
                self.db.refresh(r)

        return persisted

    def generate_all_recommendations(
        self,
        save_to_db: bool = True,
        force_refresh: bool = False,
    ) -> List[Recommendation]:
        """Run recommendation engine across all active leaks in the store."""
        stmt = (
            select(DetectedLeak)
            .where(
                DetectedLeak.store_id == self.store_id,
                DetectedLeak.status.in_(["new", "reviewed"]),
            )
        )
        rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        leaks = sorted(
            self.db.execute(stmt).scalars().all(),
            key=lambda leak: (rank.get(leak.severity, 4), -leak.sample_size),
        )
        all_recs: List[Recommendation] = []
        provider = self.provider
        try:
            for index, leak in enumerate(leaks):
                # Each AI call takes seconds; keep the request short for large stores.
                if index >= MAX_AI_LEAKS:
                    self.provider = FallbackLLMProvider()
                all_recs.extend(self.generate_recommendations_for_leak(
                    leak.id,
                    save_to_db=save_to_db,
                    force_refresh=force_refresh,
                ))
        finally:
            self.provider = provider
        return all_recs

    def _calculate_priority_score(
        self,
        leak: DetectedLeak,
        candidate: RecommendationItem,
        margin_pct: Optional[float],
        inventory: Optional[int],
    ) -> Dict[str, Any]:
        """Compute transparent 4-factor priority score (0-100 scale).

        Weights:
        - Impact: 35%
        - Confidence: 25%
        - Margin & Stock: 20%
        - Feasibility / Effort: 20%
        """
        # 1. Impact (0-100)
        severity_map = {"critical": 100.0, "high": 80.0, "medium": 55.0, "low": 30.0}
        base_severity = severity_map.get(leak.severity.lower(), 55.0)

        # Volume factor
        sample = leak.sample_size
        if sample >= 500:
            vol_score = 100.0
        elif sample >= 200:
            vol_score = 85.0
        elif sample >= 50:
            vol_score = 70.0
        else:
            vol_score = 50.0

        impact_score = round(0.60 * base_severity + 0.40 * vol_score, 1)

        # 2. Confidence (0-100)
        quality_map = {"strong": 100.0, "moderate": 70.0, "weak": 40.0}
        evidence_score = quality_map.get(leak.evidence_quality.lower(), 70.0)
        sample_conf = 100.0 if sample >= 200 else (80.0 if sample >= 50 else 50.0)
        confidence_score = round(0.50 * evidence_score + 0.50 * sample_conf, 1)

        # 3. Margin & Stock (0-100)
        if margin_pct is not None:
            if margin_pct >= 60.0:
                margin_score = 100.0
            elif margin_pct >= 40.0:
                margin_score = 80.0
            elif margin_pct >= 20.0:
                margin_score = 60.0
            else:
                margin_score = 40.0
        else:
            margin_score = 50.0  # Neutral when COGS is missing

        # Stock availability penalty
        if inventory is None:
            stock_score = 50.0
        elif inventory > 50:
            stock_score = 100.0
        elif inventory >= 20:
            stock_score = 85.0
        elif inventory >= 5:
            stock_score = 50.0
        elif inventory >= 1:
            stock_score = 25.0
        else:
            stock_score = 5.0  # Heavy penalty for 0 inventory

        margin_stock_score = round(0.50 * margin_score + 0.50 * stock_score, 1)

        # 4. Feasibility / Effort (0-100)
        effort_map = {"low": 100.0, "medium": 65.0, "high": 35.0}
        feasibility_score = effort_map.get(candidate.implementation_effort.lower(), 65.0)

        # Composite weighted score (0 - 100)
        composite = round(
            (0.35 * impact_score)
            + (0.25 * confidence_score)
            + (0.20 * margin_stock_score)
            + (0.20 * feasibility_score),
            1,
        )

        if composite >= 70.0:
            priority_tier = "high"
        elif composite >= 40.0:
            priority_tier = "medium"
        else:
            priority_tier = "low"

        return {
            "composite_score": composite,
            "priority_tier": priority_tier,
            "impact_score": impact_score,
            "confidence_score": confidence_score,
            "margin_stock_score": margin_stock_score,
            "feasibility_score": feasibility_score,
            "weights": {
                "impact": 0.35,
                "confidence": 0.25,
                "margin_stock": 0.20,
                "feasibility": 0.20,
            },
            "cogs_provided": margin_pct is not None,
            "inventory_units": inventory,
        }
