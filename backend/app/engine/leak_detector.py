"""Rule-based revenue leak detection engine with statistical rigor.

Implements the four initial approved rules:
1. Low Add-To-Cart rate vs category/store baseline.
2. Significant decline in Add-To-Cart rate vs prior period.
3. High Add-To-Cart with low checkout progression.
4. Checkout initiation with low purchase completion.

Enforces minimum sample thresholds and performs 2-proportion z-tests for statistical validity.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, List, Optional

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engine.analytics_engine import AnalyticsEngine
from app.models.ads import AdPerformanceMetric
from app.models.leak import DetectedLeak
from app.models.product import Product
from app.utils.statistics import calculate_two_proportion_z_test


@dataclass
class LeakDetectionConfig:
    """Configurable thresholds and sample size requirements for leak detection."""
    # General
    min_sample_views: int = 50
    min_sample_atcs: int = 20
    min_sample_checkouts: int = 15

    # Rule 1: Low ATC rate vs Store Baseline
    low_atc_ratio_threshold: float = 0.50  # Flag if ATC rate < 50% of store median

    # Rule 2: ATC Rate Decline vs Prior Period
    atc_decline_pct_threshold: float = 30.0  # Flag if ATC rate dropped >= 30%

    # Rule 3: High ATC, Low Checkout Progression
    low_checkout_progression_threshold: float = 25.0  # Flag if Checkout / ATC < 25%

    # Rule 4: Low Purchase Completion from Checkout
    low_purchase_completion_threshold: float = 35.0  # Flag if Purchase / Checkout < 35%


class LeakDetector:
    """Analyzes calculated funnel metrics and flags revenue leaks with evidence."""

    def __init__(
        self,
        db: Session,
        store_id: uuid.UUID,
        config: Optional[LeakDetectionConfig] = None,
    ):
        self.db = db
        self.store_id = store_id
        self.config = config or LeakDetectionConfig()
        self.analytics = AnalyticsEngine(db, store_id)

    def run_detection(
        self,
        start_date: date,
        end_date: date,
        save_to_db: bool = True,
    ) -> List[DetectedLeak]:
        """Execute all 4 rules across the store catalog over the given date range."""
        product_rows = self.analytics.compute_product_metrics_table(start_date, end_date)

        # Calculate store benchmark medians across eligible products (views >= min_sample)
        valid_atc_rates = [
            float(r["add_to_cart_rate"])
            for r in product_rows
            if r["views"] >= self.config.min_sample_views and r["add_to_cart_rate"] is not None
        ]
        store_median_atc = float(np.median(valid_atc_rates)) if valid_atc_rates else 4.0

        valid_chk_rates = [
            float(r["checkout_rate"])
            for r in product_rows
            if r["add_to_carts"] >= self.config.min_sample_atcs and r["checkout_rate"] is not None
        ]
        store_median_chk = float(np.median(valid_chk_rates)) if valid_chk_rates else 60.0

        valid_pur_rates = [
            float(r["purchase_rate"])
            for r in product_rows
            if r["checkout_starts"] >= self.config.min_sample_checkouts and r["purchase_rate"] is not None
        ]
        store_median_pur = float(np.median(valid_pur_rates)) if valid_pur_rates else 70.0

        # Prior comparison period for Rule 2 (ATC Decline)
        period_len = (end_date - start_date).days
        prior_start = start_date - timedelta(days=period_len)
        prior_end = start_date
        prior_rows = {
            r["product"].id: r
            for r in self.analytics.compute_product_metrics_table(prior_start, prior_end)
        }

        flagged_leaks: List[DetectedLeak] = []

        for row in product_rows:
            p = row["product"]
            v = row["views"]
            a = row["add_to_carts"]
            c = row["checkout_starts"]
            pur = row["purchases"]
            atc_rate = float(row["add_to_cart_rate"]) if row["add_to_cart_rate"] is not None else 0.0
            chk_rate = float(row["checkout_rate"]) if row["checkout_rate"] is not None else 0.0
            pur_rate = float(row["purchase_rate"]) if row["purchase_rate"] is not None else 0.0

            # ── RULE 1: Low Add-to-Cart Rate vs Baseline ───────────────────────
            if v >= self.config.min_sample_views and row["add_to_cart_rate"] is not None:
                threshold = store_median_atc * self.config.low_atc_ratio_threshold
                if atc_rate < threshold:
                    # Statistical test: observed vs benchmark
                    expected_atcs = int(round(store_median_atc / 100.0 * v))
                    z_res = calculate_two_proportion_z_test(a, v, expected_atcs, v)
                    p_val = z_res.p_value
                    is_sig = z_res.is_statistically_significant

                    deficit_pct = ((store_median_atc - atc_rate) / store_median_atc) * 100
                    severity = "critical" if deficit_pct >= 60 else "high"
                    evidence_quality = "strong" if is_sig and v >= 100 else "moderate"

                    leak = DetectedLeak(
                        store_id=self.store_id,
                        product_id=p.id,
                        leak_type="low_atc_rate",
                        metric_affected="add_to_cart_rate",
                        observed_value=Decimal(str(round(atc_rate, 2))),
                        baseline_value=Decimal(str(round(store_median_atc, 2))),
                        sample_size=v,
                        period_start=start_date,
                        period_end=end_date,
                        severity=severity,
                        confidence_score=Decimal(str(round(1.0 - min(p_val, 0.99), 2))),
                        evidence_quality=evidence_quality,
                        reason=(
                            f"Add-to-cart rate ({atc_rate:.2f}%) is {deficit_pct:.1f}% below store median "
                            f"({store_median_atc:.2f}%) across {v:,} product views."
                            f"{' (Statistically significant p < 0.05)' if is_sig else ''}"
                        ),
                        status="new",
                    )
                    flagged_leaks.append(leak)

            # ── RULE 2: Significant Decline in Add-to-Cart Rate ────────────────
            if (v >= self.config.min_sample_views and p.id in prior_rows
                    and row["add_to_cart_rate"] is not None):
                prior = prior_rows[p.id]
                prior_v = prior["views"]
                prior_atc = float(prior["add_to_cart_rate"]) if prior["add_to_cart_rate"] is not None else 0.0

                if prior_v >= self.config.min_sample_views and prior_atc > 0:
                    decline_pct = ((prior_atc - atc_rate) / prior_atc) * 100
                    if decline_pct >= self.config.atc_decline_pct_threshold:
                        z_res = calculate_two_proportion_z_test(a, v, prior["add_to_carts"], prior_v)
                        p_val = z_res.p_value
                        is_sig = z_res.is_statistically_significant
                        severity = "critical" if decline_pct >= 50 else "high"
                        evidence_quality = "strong" if is_sig else "moderate"

                        leak = DetectedLeak(
                            store_id=self.store_id,
                            product_id=p.id,
                            leak_type="atc_rate_decline",
                            metric_affected="add_to_cart_rate",
                            observed_value=Decimal(str(round(atc_rate, 2))),
                            baseline_value=Decimal(str(round(prior_atc, 2))),
                            sample_size=v,
                            period_start=start_date,
                            period_end=end_date,
                            severity=severity,
                            confidence_score=Decimal(str(round(1.0 - min(p_val, 0.99), 2))),
                            evidence_quality=evidence_quality,
                            reason=(
                                f"Add-to-cart rate dropped by {decline_pct:.1f}% vs prior comparison period "
                                f"(from {prior_atc:.2f}% down to {atc_rate:.2f}%)."
                                f"{' (Statistically significant p < 0.05)' if is_sig else ''}"
                            ),
                            status="new",
                        )
                        flagged_leaks.append(leak)

            # ── RULE 3: High Add-to-Cart, Low Checkout Progression ──────────────
            if a >= self.config.min_sample_atcs and row["checkout_rate"] is not None:
                if chk_rate < self.config.low_checkout_progression_threshold:
                    dropoff_pct = 100.0 - chk_rate
                    severity = "high" if dropoff_pct >= 80 else "medium"

                    leak = DetectedLeak(
                        store_id=self.store_id,
                        product_id=p.id,
                        leak_type="high_atc_low_checkout",
                        metric_affected="checkout_rate",
                        observed_value=Decimal(str(round(chk_rate, 2))),
                        baseline_value=Decimal(str(round(store_median_chk, 2))),
                        sample_size=a,
                        period_start=start_date,
                        period_end=end_date,
                        severity=severity,
                        confidence_score=Decimal("0.90"),
                        evidence_quality="strong" if a >= 50 else "moderate",
                        reason=(
                            f"Strong cart additions ({a:,} ATCs), but {dropoff_pct:.1f}% abandon before "
                            f"reaching checkout (observed checkout progression: {chk_rate:.1f}% vs store benchmark {store_median_chk:.1f}%)."
                        ),
                        status="new",
                    )
                    flagged_leaks.append(leak)

            # ── RULE 4: Checkout Initiation, Low Purchase Completion ────────────
            if c >= self.config.min_sample_checkouts and row["purchase_rate"] is not None:
                if pur_rate < self.config.low_purchase_completion_threshold:
                    payment_dropoff_pct = 100.0 - pur_rate
                    severity = "high" if payment_dropoff_pct >= 75 else "medium"

                    leak = DetectedLeak(
                        store_id=self.store_id,
                        product_id=p.id,
                        leak_type="low_purchase_completion",
                        metric_affected="purchase_rate",
                        observed_value=Decimal(str(round(pur_rate, 2))),
                        baseline_value=Decimal(str(round(store_median_pur, 2))),
                        sample_size=c,
                        period_start=start_date,
                        period_end=end_date,
                        severity=severity,
                        confidence_score=Decimal("0.85"),
                        evidence_quality="moderate",
                        reason=(
                            f"Checkout was initiated ({c:,} checkouts), but {payment_dropoff_pct:.1f}% "
                            f"abandoned during payment (completion: {pur_rate:.1f}% vs store baseline {store_median_pur:.1f}%)."
                        ),
                        status="new",
                    )
                    flagged_leaks.append(leak)

        # GA4 and PostHog provide store-level funnel metrics, not reliable product
        # mappings. Use those aggregates only when pixel product events are absent.
        current_funnel = self.analytics.compute_funnel_breakdown(start_date, end_date)
        device_segments = {
            str(segment.segment_value).strip().lower(): segment
            for segment in current_funnel.device_breakdown
        }
        mobile = device_segments.get("mobile")
        desktop = device_segments.get("desktop")
        if (
            mobile
            and desktop
            and mobile.views >= 100
            and desktop.views >= 100
            and mobile.conversion_rate is not None
            and desktop.conversion_rate is not None
            and float(desktop.conversion_rate) > 0
        ):
            mobile_rate = float(mobile.conversion_rate)
            desktop_rate = float(desktop.conversion_rate)
            gap_pct = (desktop_rate - mobile_rate) / desktop_rate * 100
            if gap_pct >= 30:
                flagged_leaks.append(
                    DetectedLeak(
                        store_id=self.store_id,
                        product_id=None,
                        leak_type="device_conversion_gap",
                        metric_affected="conversion_rate",
                        observed_value=Decimal(str(round(mobile_rate, 2))),
                        baseline_value=Decimal(str(round(desktop_rate, 2))),
                        sample_size=mobile.views,
                        period_start=start_date,
                        period_end=end_date,
                        severity="medium",
                        confidence_score=Decimal("0.60"),
                        evidence_quality="moderate",
                        reason=(
                            f"Mobile conversion was directionally {gap_pct:.1f}% below desktop "
                            f"({mobile_rate:.2f}% from {mobile.views} views vs "
                            f"{desktop_rate:.2f}% from {desktop.views} views); no statistical "
                            "significance is claimed."
                        ),
                        status="new",
                    )
                )

        if current_funnel.data_source in {"ga4", "posthog", "mixpanel"}:
            prior_funnel = self.analytics.compute_funnel_breakdown(prior_start, prior_end)

            def stage_counts(funnel: Any) -> dict[str, Any]:
                return {stage.stage: stage for stage in funnel.stages}

            current_stages = stage_counts(current_funnel)
            prior_stages = stage_counts(prior_funnel)
            current_views = current_stages.get("Product Views")
            current_atcs = current_stages.get("Add to Cart")
            current_checkouts = current_stages.get("Checkout Started")
            current_purchases = current_stages.get("Purchases Completed")
            prior_views = prior_stages.get("Product Views")
            prior_atcs = prior_stages.get("Add to Cart")

            if (
                current_views
                and current_atcs
                and prior_views
                and prior_atcs
                and current_views.available
                and current_atcs.available
                and prior_views.available
                and prior_atcs.available
                and current_views.count >= self.config.min_sample_views
                and prior_views.count >= self.config.min_sample_views
                and current_atcs.count <= current_views.count
                and prior_atcs.count <= prior_views.count
            ):
                observed_atc = current_atcs.count / current_views.count * 100
                baseline_atc = prior_atcs.count / prior_views.count * 100
                decline_pct = (
                    (baseline_atc - observed_atc) / baseline_atc * 100
                    if baseline_atc > 0
                    else 0
                )
                if decline_pct >= self.config.atc_decline_pct_threshold:
                    flagged_leaks.append(
                        DetectedLeak(
                            store_id=self.store_id,
                            product_id=None,
                            leak_type="atc_rate_decline",
                            metric_affected="add_to_cart_rate",
                            observed_value=Decimal(str(round(observed_atc, 2))),
                            baseline_value=Decimal(str(round(baseline_atc, 2))),
                            sample_size=current_views.count,
                            period_start=start_date,
                            period_end=end_date,
                            severity="high" if decline_pct < 50 else "critical",
                            confidence_score=Decimal("0.60"),
                            evidence_quality="moderate",
                            reason=(
                                f"Storewide add-to-cart rate declined directionally by {decline_pct:.1f}% "
                                f"from {baseline_atc:.2f}% to {observed_atc:.2f}% using "
                                f"{current_funnel.data_source} aggregates; this is not a user-level "
                                "statistical significance claim."
                            ),
                            status="new",
                        )
                    )

            if (
                current_atcs
                and current_checkouts
                and current_atcs.available
                and current_checkouts.available
                and current_atcs.count >= self.config.min_sample_atcs
                and current_checkouts.count <= current_atcs.count
            ):
                checkout_rate = current_checkouts.count / current_atcs.count * 100
                if checkout_rate < self.config.low_checkout_progression_threshold:
                    flagged_leaks.append(
                        DetectedLeak(
                            store_id=self.store_id,
                            product_id=None,
                            leak_type="high_atc_low_checkout",
                            metric_affected="checkout_rate",
                            observed_value=Decimal(str(round(checkout_rate, 2))),
                            baseline_value=Decimal(
                                str(self.config.low_checkout_progression_threshold)
                            ),
                            sample_size=current_atcs.count,
                            period_start=start_date,
                            period_end=end_date,
                            severity="high" if checkout_rate < 10 else "medium",
                            confidence_score=Decimal("0.60"),
                            evidence_quality="moderate",
                            reason=(
                                f"Storewide checkout progression was {checkout_rate:.2f}% "
                                f"({current_checkouts.count} checkouts from {current_atcs.count} "
                                f"add-to-cart events) in {current_funnel.data_source} data."
                            ),
                            status="new",
                        )
                    )

            if (
                current_checkouts
                and current_purchases
                and current_checkouts.available
                and current_purchases.available
                and current_checkouts.count >= self.config.min_sample_checkouts
                and current_purchases.count <= current_checkouts.count
            ):
                purchase_rate = current_purchases.count / current_checkouts.count * 100
                if purchase_rate < self.config.low_purchase_completion_threshold:
                    flagged_leaks.append(
                        DetectedLeak(
                            store_id=self.store_id,
                            product_id=None,
                            leak_type="low_purchase_completion",
                            metric_affected="purchase_rate",
                            observed_value=Decimal(str(round(purchase_rate, 2))),
                            baseline_value=Decimal(
                                str(self.config.low_purchase_completion_threshold)
                            ),
                            sample_size=current_checkouts.count,
                            period_start=start_date,
                            period_end=end_date,
                            severity="high" if purchase_rate < 25 else "medium",
                            confidence_score=Decimal("0.60"),
                            evidence_quality="moderate",
                            reason=(
                                f"Storewide checkout completion was {purchase_rate:.2f}% "
                                f"({current_purchases.count} recorded purchases from "
                                f"{current_checkouts.count} checkouts). Purchase and analytics "
                                "sources remain separately attributed."
                            ),
                            status="new",
                        )
                    )

        ad_prior_start = start_date - timedelta(days=(end_date - start_date).days + 1)
        ad_prior_end = start_date - timedelta(days=1)
        for provider in ("google_ads", "meta_ads"):
            ad_rows = self.db.execute(
                select(AdPerformanceMetric).where(
                    AdPerformanceMetric.store_id == self.store_id,
                    AdPerformanceMetric.provider == provider,
                    AdPerformanceMetric.ad_id == "",
                    AdPerformanceMetric.report_date >= ad_prior_start,
                    AdPerformanceMetric.report_date <= end_date,
                )
            ).scalars().all()
            prior_rows_for_provider = [
                row for row in ad_rows if ad_prior_start <= row.report_date <= ad_prior_end
            ]
            current_rows_for_provider = [
                row for row in ad_rows if start_date <= row.report_date <= end_date
            ]

            def summarize_ads(rows: list[AdPerformanceMetric]) -> dict[str, Any]:
                groups: dict[tuple[str, str, str, str], list[AdPerformanceMetric]] = {}
                for row in rows:
                    key = (
                        row.currency or "UNKNOWN",
                        row.account_timezone or "UNKNOWN",
                        row.attribution_window or "UNKNOWN",
                        row.provider,
                    )
                    groups.setdefault(key, []).append(row)
                if len(groups) != 1:
                    return {}
                grouped = next(iter(groups.values()))
                if (
                    not grouped
                    or any(row.spend is None for row in grouped)
                    or any(row.clicks is None for row in grouped)
                    or any(row.attributed_conversions is None for row in grouped)
                    or grouped[0].attribution_window in (None, "", "UNKNOWN")
                ):
                    return {}
                return {
                    "spend": sum((row.spend for row in grouped), start=Decimal("0")),
                    "clicks": sum(int(row.clicks) for row in grouped),
                    "conversions": sum(
                        (row.attributed_conversions for row in grouped),
                        start=Decimal("0"),
                    ),
                    "currency": grouped[0].currency,
                    "attribution": grouped[0].attribution_window,
                }

            previous = summarize_ads(prior_rows_for_provider)
            current = summarize_ads(current_rows_for_provider)
            if (
                not previous
                or not current
                or previous["clicks"] < 50
                or current["clicks"] < 50
                or previous["spend"] <= 0
                or previous["conversions"] <= 0
            ):
                continue

            spend_increase_pct = (
                (current["spend"] - previous["spend"]) / previous["spend"] * 100
            )
            conversion_decline_pct = (
                (previous["conversions"] - current["conversions"])
                / previous["conversions"]
                * 100
            )
            if spend_increase_pct < 25 or conversion_decline_pct < 25:
                continue

            flagged_leaks.append(
                DetectedLeak(
                    store_id=self.store_id,
                    product_id=None,
                    leak_type=f"{provider}_conversion_decline",
                    metric_affected="platform_reported_conversions",
                    observed_value=current["conversions"],
                    baseline_value=previous["conversions"],
                    sample_size=current["clicks"],
                    period_start=start_date,
                    period_end=end_date,
                    severity="medium",
                    confidence_score=Decimal("0.60"),
                    evidence_quality="moderate",
                    reason=(
                        f"{provider} reported conversions declined by {conversion_decline_pct:.1f}% "
                        f"while spend increased by {spend_increase_pct:.1f}% "
                        f"({current['currency']}; attribution {current['attribution']}). "
                        "These are platform-reported conversions, not verified Shopify purchases; "
                        "no campaign-to-product mapping is inferred."
                    ),
                    status="new",
                )
            )

        if not save_to_db or not flagged_leaks:
            return flagged_leaks

        existing_rows = self.db.execute(
            # Match open leaks from any period: the window moves every day.
            select(DetectedLeak)
            .where(
                DetectedLeak.store_id == self.store_id,
                DetectedLeak.status.in_(["new", "reviewed"]),
            )
            .order_by(DetectedLeak.detected_at.desc())
        ).scalars().all()
        existing_by_identity = {}
        for existing in existing_rows:
            identity = (existing.product_id, existing.leak_type)
            existing_by_identity.setdefault(identity, existing)

        persisted: List[DetectedLeak] = []
        for leak in flagged_leaks:
            existing = existing_by_identity.get((leak.product_id, leak.leak_type))
            if existing is None:
                self.db.add(leak)
                persisted.append(leak)
                continue

            existing.period_start = leak.period_start
            existing.period_end = leak.period_end
            existing.metric_affected = leak.metric_affected
            existing.observed_value = leak.observed_value
            existing.baseline_value = leak.baseline_value
            existing.sample_size = leak.sample_size
            existing.severity = leak.severity
            existing.confidence_score = leak.confidence_score
            existing.evidence_quality = leak.evidence_quality
            existing.reason = leak.reason
            persisted.append(existing)

        self.db.commit()
        return persisted
