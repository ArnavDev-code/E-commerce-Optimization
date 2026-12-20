"""Deterministic rule-based fallback provider for diagnosis and recommendations.

Requires no external API keys, zero network connectivity, and guarantees
reproducible, mathematically grounded, and schema-compliant outputs.
"""

from __future__ import annotations

from typing import Any, Dict, List
from app.llm.base import (
    BaseLLMProvider,
    ConfirmedObservation,
    DiagnosisOutput,
    HypothesisExplanation,
    RecommendationItem,
)


class FallbackLLMProvider(BaseLLMProvider):
    """Deterministic fallback provider executing vetted CRO logic."""

    @property
    def provider_name(self) -> str:
        return "fallback"

    def is_available(self) -> bool:
        return True

    def diagnose_leak(self, context: Dict[str, Any]) -> DiagnosisOutput:
        leak_type = context.get("leak_type", "")
        product_name = context.get("product_title", "Product")
        observed = str(context.get("observed_value", "0"))
        baseline = str(context.get("baseline_value", "0"))
        sample = int(context.get("sample_size", 0))
        p_val = context.get("p_value")
        is_sig = context.get("is_significant", False)
        metric_name = context.get("metric_affected", "conversion_rate")
        price = context.get("price")
        unit_cost = context.get("unit_cost")
        stock = context.get("inventory_quantity")
        affected_scope = context.get("affected_scope", "product")

        if affected_scope == "ads":
            provider = "Google Ads" if leak_type.startswith("google_ads") else "Meta Ads"
            return DiagnosisOutput(
                issue_summary=(
                    f"{provider} reported conversions changed from {baseline} to {observed} "
                    "while ad spend increased."
                ),
                observations=[
                    ConfirmedObservation(
                        metric="Platform-reported conversions",
                        observed_value=observed,
                        baseline_value=baseline,
                        sample_size=sample,
                        context=(
                            f"Reported by {provider}; these are not verified Shopify purchases."
                        ),
                    )
                ],
                hypotheses=[
                    HypothesisExplanation(
                        hypothesis=(
                            "Attribution settings, campaign mix, or traffic quality may have changed; "
                            "the aggregate evidence does not establish which cause applies."
                        ),
                        supporting_signals=[
                            "Platform-reported conversions declined while spend increased."
                        ],
                        likelihood="low",
                    )
                ],
                missing_information=[
                    "Campaign-level results partitioned by a consistent attribution window.",
                    "Explicit campaign-to-landing-page mapping, if store activity is to be compared.",
                ],
                recommended_investigation=[
                    "Review the same provider's campaign reports using matching currency and attribution settings.",
                    "Keep platform-reported conversions separate from Shopify order counts.",
                ],
                recommended_actions=[
                    "Validate the campaign and attribution data before changing budgets or landing pages."
                ],
                confidence_level="low",
            )

        if affected_scope == "store":
            return DiagnosisOutput(
                issue_summary=(
                    f"Storewide {metric_name} was {observed}% compared with {baseline}% "
                    "for the available comparison period."
                ),
                observations=[
                    ConfirmedObservation(
                        metric=metric_name,
                        observed_value=f"{observed}%",
                        baseline_value=f"{baseline}%",
                        sample_size=sample,
                        context="Aggregated analytics evidence; no product-level attribution is available.",
                    )
                ],
                hypotheses=[
                    HypothesisExplanation(
                        hypothesis=(
                            "Traffic mix, storefront experience, or analytics coverage may have changed; "
                            "the current aggregate does not identify a root cause."
                        ),
                        supporting_signals=[
                            f"Observed {metric_name} differs from its recorded baseline."
                        ],
                        likelihood="low",
                    )
                ],
                missing_information=[
                    "Comparable device- and traffic-source-level outcomes.",
                    "Product-level event mapping for locating the affected journey step.",
                ],
                recommended_investigation=[
                    "Check event coverage and compare equivalent date ranges by device and source.",
                    "Review storefront and checkout changes during the reporting period.",
                ],
                recommended_actions=[
                    "Validate analytics coverage before changing the storefront.",
                    "If the issue persists, test one documented change and measure the same metric.",
                ],
                confidence_level="low",
            )

        if leak_type == "low_atc_rate":
            return DiagnosisOutput(
                issue_summary=(
                    f"'{product_name}' had an Add-to-Cart rate of {observed}% across {sample:,} "
                    f"views, below the recorded catalog baseline of {baseline}%."
                ),
                observations=[
                    ConfirmedObservation(
                        metric="Add-to-Cart Rate",
                        observed_value=f"{observed}%",
                        baseline_value=f"{baseline}%",
                        sample_size=sample,
                        context=f"Tested against catalog median across {sample:,} product views."
                        + (" Statistically significant (p < 0.05)." if is_sig else " Directional evidence."),
                    ),
                    ConfirmedObservation(
                        metric="Pricing & Economics",
                        observed_value=f"${price:.2f}" if price is not None else "Unknown",
                        baseline_value="Unavailable",
                        sample_size=1,
                        context=(
                            f"Gross margin: {context.get('margin_pct', 'N/A')}%"
                            if context.get('margin_pct') is not None
                            else "COGS not provided."
                        ),
                    ),
                ],
                hypotheses=[
                    HypothesisExplanation(
                        hypothesis="Product imagery or copy may not clearly communicate product value.",
                        supporting_signals=["Observed add-to-cart rate is below the available baseline."],
                        likelihood="high",
                    ),
                    HypothesisExplanation(
                        hypothesis="Shipping or return-policy uncertainty may contribute to purchase hesitation.",
                        supporting_signals=["Observed add-to-cart rate is below the available baseline."],
                        likelihood="medium",
                    ),
                    HypothesisExplanation(
                        hypothesis="Social-proof placement may be worth reviewing.",
                        supporting_signals=["Observed add-to-cart rate is below the available baseline."],
                        likelihood="medium",
                    ),
                ],
                missing_information=[
                    "Mobile scroll depth distribution (percentage of visitors who reach the Add-to-Cart button).",
                    "Traffic source breakdown (paid social vs. organic search conversion delta).",
                    "Page load speed and Largest Contentful Paint (LCP) across mobile devices.",
                ],
                recommended_investigation=[
                    "Inspect session recordings or scroll-map data to confirm whether mobile visitors view the Buy Box.",
                    "Segment ATC rate by traffic source in GA4 to check if low conversion is confined to paid ads.",
                    "Verify that all product variants and size options display clear availability without confusion.",
                ],
                recommended_actions=[
                    "Test a clearer, persistent Add-to-Cart control and verify variant availability.",
                    "Prominently place verified customer review stars and photo snippets directly beside product price.",
                    "Add transparent shipping and return badges (e.g., 'Free 3-day shipping & 30-day returns') above the fold.",
                ],
                confidence_level="high" if is_sig and sample >= 100 else "medium",
            )

        elif leak_type == "atc_rate_decline":
            return DiagnosisOutput(
                issue_summary=(
                    f"'{product_name}' experienced a decline in Add-to-Cart rate from {baseline}% "
                    f"down to {observed}% over recent comparison periods."
                ),
                observations=[
                    ConfirmedObservation(
                        metric="Add-to-Cart Rate Delta",
                        observed_value=f"{observed}%",
                        baseline_value=f"{baseline}%",
                        sample_size=sample,
                        context=f"Comparison vs prior equivalent period across {sample:,} recent visits."
                        + (" Statistically significant drop (p < 0.05)." if is_sig else " Potential emerging trend."),
                    ),
                    ConfirmedObservation(
                        metric="Inventory Status",
                        observed_value=f"{stock} units" if stock is not None else "Unknown",
                        baseline_value="Unavailable",
                        sample_size=1,
                        context=(
                            "Current variant inventory is available."
                            if stock is not None
                            else "Current variant inventory was not available."
                        ),
                    ),
                ],
                hypotheses=[
                    HypothesisExplanation(
                        hypothesis="Low current variant availability may be contributing to the decline.",
                        supporting_signals=[
                            f"Current inventory level is {stock} units" if stock is not None else "Stock levels unconfirmed",
                            "Add-to-cart rate declined versus the prior period.",
                        ],
                        likelihood="medium" if stock is not None and stock < 20 else "low",
                    ),
                    HypothesisExplanation(
                        hypothesis="A storefront usability or technical issue could contribute to the decline.",
                        supporting_signals=[
                            "The available evidence does not include theme-change or device diagnostics.",
                        ],
                        likelihood="low",
                    ),
                    HypothesisExplanation(
                        hypothesis="A change in traffic-source mix may have contributed to the decline.",
                        supporting_signals=[
                            "Traffic-source segment outcomes were not included in this product-level finding.",
                        ],
                        likelihood="low",
                    ),
                ],
                missing_information=[
                    "Theme and Shopify app change log around the date of the conversion drop.",
                    "Variant-level historical stockout log during the comparison window.",
                    "Client-side JavaScript error logs from storefront visitors.",
                ],
                recommended_investigation=[
                    "Cross-reference the drop date with Shopify theme publishes and app installations.",
                    "Check if core product variants (e.g. sizes M/L) were marked Out of Stock.",
                    "Perform test checkout on both iOS Safari and Android Chrome to test button responsiveness.",
                ],
                recommended_actions=[
                    "Enable 'Back in Stock' email notifications on sold-out variants with estimated restock dates.",
                    "Run automated storefront script checks to verify Add-to-Cart AJAX triggers fire without console errors.",
                    "Compare the decline by traffic source before making campaign changes.",
                ],
                confidence_level="high" if is_sig else "medium",
            )

        elif leak_type == "high_atc_low_checkout":
            return DiagnosisOutput(
                issue_summary=(
                    f"Shoppers show strong intent by adding '{product_name}' to cart ({sample:,} additions), "
                    f"but only {observed}% proceed to checkout (store benchmark is {baseline}%)."
                ),
                observations=[
                    ConfirmedObservation(
                        metric="Cart-to-Checkout Progression",
                        observed_value=f"{observed}%",
                        baseline_value=f"{baseline}%",
                        sample_size=sample,
                        context=f"Only {observed}% of {sample:,} cart additions transitioned to checkout initiation.",
                    ),
                ],
                hypotheses=[
                    HypothesisExplanation(
                        hypothesis="Shipping cost or delivery information may contribute to drop-off before checkout.",
                        supporting_signals=[
                            f"{float(observed):.1f}% checkout progression indicates dropoff occurs before reaching Shopify checkout",
                        ],
                        likelihood="medium",
                    ),
                    HypothesisExplanation(
                        hypothesis="Checkout visibility or cart usability may contribute to drop-off.",
                        supporting_signals=[
                            "Cart additions exceed checkout starts in the observed funnel.",
                        ],
                        likelihood="medium",
                    ),
                    HypothesisExplanation(
                        hypothesis="Payment-option availability may affect later checkout completion, but is not measured here.",
                        supporting_signals=[
                            "Payment-step diagnostics were not included in the available evidence.",
                        ],
                        likelihood="low",
                    ),
                ],
                missing_information=[
                    "Cart drawer vs /cart full page view distribution.",
                    "Shipping estimator usage rate inside the shopping cart.",
                    "Coupon code input error rate in the cart interface.",
                ],
                recommended_investigation=[
                    "Verify how shipping rates and thresholds are communicated in the cart drawer.",
                    "Audit cart drawer load performance and ensure CTA is fixed and visible above mobile keyboard.",
                    "Inspect whether discount code errors cause frustration in the cart.",
                ],
                recommended_actions=[
                    "Introduce a dynamic Free Shipping Progress Bar (e.g. 'Add $15 for Free Shipping') in the cart drawer.",
                    "Embed 1-click accelerated checkout buttons (Shop Pay, Apple Pay) directly inside the cart drawer.",
                    "Simplify cart drawer by removing distracting third-party cross-sells that obscure the primary Checkout CTA.",
                ],
                confidence_level="high" if is_sig and sample >= 100 else "medium",
            )

        elif leak_type == "low_purchase_completion":
            return DiagnosisOutput(
                issue_summary=(
                    f"Checkout was initiated for '{product_name}' ({sample:,} times), but only {observed}% "
                    f"completed payment (store benchmark: {baseline}%)."
                ),
                observations=[
                    ConfirmedObservation(
                        metric="Checkout-to-Purchase Completion",
                        observed_value=f"{observed}%",
                        baseline_value=f"{baseline}%",
                        sample_size=sample,
                        context=f"Of {sample:,} initiated checkouts, only {observed}% resulted in a completed order.",
                    ),
                ],
                hypotheses=[
                    HypothesisExplanation(
                        hypothesis="Unexpected totals or delivery terms may contribute to checkout abandonment.",
                        supporting_signals=[
                            "Recorded purchases are lower than checkout starts.",
                        ],
                        likelihood="medium",
                    ),
                    HypothesisExplanation(
                        hypothesis="A payment method or gateway issue may contribute; gateway diagnostics are unavailable.",
                        supporting_signals=[
                            "The available evidence does not identify a checkout step or gateway error.",
                        ],
                        likelihood="low",
                    ),
                    HypothesisExplanation(
                        hypothesis="Checkout trust information may be worth reviewing.",
                        supporting_signals=[
                            "Customer-segment and trust-interaction data were not included.",
                        ],
                        likelihood="low",
                    ),
                ],
                missing_information=[
                    "Shopify Checkout step dropoff breakdown (Customer Info vs Shipping Method vs Payment Method).",
                    "Payment gateway error and decline logs.",
                    "Zip code / regional shipping rate variance.",
                ],
                recommended_investigation=[
                    "Review Shopify Analytics > 'Checkout funnels' to isolate the exact checkout step where abandonments occur.",
                    "Check payment provider gateway dashboard for credit card decline codes or gateway latency.",
                    "Audit shipping zone configuration for unintentional expensive rate spikes.",
                ],
                recommended_actions=[
                    "Activate Shop Pay and express digital wallets to enable seamless 1-tap checkout completion.",
                    "Display money-back guarantees, secure 256-bit encryption badges, and clear return policy in checkout footer.",
                    "Offer flat-rate or free economy shipping options to eliminate price shock at final payment.",
                ],
                confidence_level="high" if is_sig and sample >= 100 else "medium",
            )

        else:
            return DiagnosisOutput(
                issue_summary=f"Conversion dropoff identified for '{product_name}' on metric '{metric_name}'.",
                observations=[
                    ConfirmedObservation(
                        metric=metric_name,
                        observed_value=str(observed),
                        baseline_value=str(baseline),
                        sample_size=sample,
                        context="Deterministic leak detection.",
                    )
                ],
                hypotheses=[
                    HypothesisExplanation(
                        hypothesis="Funnel friction or messaging mismatch across buyer journey.",
                        supporting_signals=["Observed metric lags benchmark."],
                        likelihood="medium",
                    )
                ],
                missing_information=["Granular event telemetry and session recordings."],
                recommended_investigation=["Review customer journey logs and checkout telemetry."],
                recommended_actions=["Run controlled test modifying product messaging and call-to-action."],
                confidence_level="medium",
            )

    def generate_recommendations(self, context: Dict[str, Any]) -> List[RecommendationItem]:
        leak_type = context.get("leak_type", "")
        product_name = context.get("product_title", "Product")
        observed = str(context.get("observed_value", "0"))
        baseline = str(context.get("baseline_value", "0"))
        margin_pct = context.get("margin_pct")
        stock = context.get("inventory_quantity")

        if context.get("affected_scope") == "ads":
            provider = "Google Ads" if leak_type.startswith("google_ads") else "Meta Ads"
            evidence_package = context.get("evidence_package", {})
            evidence_items = evidence_package.get("items", []) if isinstance(evidence_package, dict) else []
            refs = ["EV-LEAK-001"]
            refs.extend(
                item["evidence_id"]
                for item in evidence_items
                if isinstance(item, dict)
                and item.get("source_provider") == leak_type.removesuffix("_conversion_decline")
                and isinstance(item.get("evidence_id"), str)
            )
            return [
                RecommendationItem(
                    title=f"Review {provider} Reported Conversion Trend",
                    cro_category="paid_acquisition",
                    target_stage="paid_acquisition",
                    detected_problem=(
                        f"{provider} platform-reported conversions changed from {baseline} "
                        f"to {observed} while recorded ad spend increased."
                    ),
                    verified_observations=[
                        f"Platform-reported conversions: {observed} current versus {baseline} previous."
                    ],
                    potential_explanations=[
                        "Attribution settings, campaign mix, or traffic quality may have changed."
                    ],
                    evidence_refs=refs,
                    suggested_action=(
                        "Review spend and platform-reported conversions within the same attribution window. "
                        "Compare landing-page traffic only where an explicit mapping exists."
                    ),
                    business_reason=(
                        "This flags a platform-reported trend for investigation; it is not proof of Shopify "
                        "orders or a campaign-to-product relationship."
                    ),
                    implementation_effort="medium",
                    confidence_level="low",
                    confidence_explanation="The aggregate trend does not establish campaign-level causality.",
                    risks_or_prerequisites=[
                        "Keep provider-reported conversions separate from verified Shopify purchases."
                    ],
                    missing_data=["Campaign-to-landing-page mapping, if campaign-level analysis is needed."],
                    metric_to_monitor="platform_reported_conversions",
                )
            ]

        if context.get("affected_scope") == "store":
            metric = context.get("metric_affected", "conversion_rate")
            is_device_gap = leak_type == "device_conversion_gap"
            return [
                RecommendationItem(
                    title=(
                        "Investigate the Mobile Conversion Gap"
                        if is_device_gap
                        else f"Investigate Storewide {str(metric).replace('_', ' ').title()}"
                    ),
                    target_stage=(
                        "cart"
                        if leak_type == "high_atc_low_checkout"
                        else "checkout"
                        if leak_type == "low_purchase_completion"
                        else "product_page"
                    ),
                    detected_problem=(
                        f"Storewide {metric} was {observed}% compared with {baseline}% "
                        "in the available analytics evidence."
                    ),
                    verified_observations=[
                        f"{metric}: {observed}% observed versus {baseline}% baseline."
                    ],
                    potential_explanations=[
                        "The aggregate does not establish a root cause; validate event coverage and segments."
                    ],
                    evidence_refs=["EV-LEAK-001"],
                    suggested_action=(
                        (
                            "Review the mobile journey for usability, loading, and checkout issues, then test "
                            "one verified change against the same conversion metric."
                        )
                        if is_device_gap
                        else (
                            "Check analytics coverage and review the affected funnel step by device and traffic source. "
                            "Run one controlled change only after a specific friction point is verified."
                        )
                    ),
                    business_reason=(
                        "The recommendation is to investigate the observed aggregate gap; no conversion lift "
                        "or financial recovery is assumed."
                    ),
                    why_it_helps="Separates a verified metric change from causes that still require investigation.",
                    implementation_effort="medium",
                    confidence_level="low",
                    confidence_explanation="Store-level aggregated evidence does not identify a root cause.",
                    risks_or_prerequisites=[
                        "Confirm that analytics events and purchase data cover comparable date ranges."
                    ],
                    missing_data=[
                        "Device- and source-level outcomes with sufficient sample sizes."
                    ],
                    metric_to_monitor=metric,
                )
            ]

        items: List[RecommendationItem] = []

        if leak_type == "low_atc_rate":
            items.append(
                RecommendationItem(
                    title=f"Add Sticky Mobile Add-to-Cart & Trust Badges on {product_name}",
                    target_stage="product_page",
                    expected_direction="increase",
                    detected_problem=(
                        f"Add-to-cart rate is {observed}%, lagging store benchmark of {baseline}% on {product_name}."
                    ),
                    suggested_action=(
                        "Implement a persistent sticky Add-to-Cart bottom bar on mobile screens with visible "
                        "star ratings, stock reassurance, and primary variant selector."
                    ),
                    business_reason=(
                        "Keeps the primary conversion action accessible. Measure add-to-cart rate before and "
                        "after the change; the impact is not assumed."
                    ),
                    implementation_effort="low",
                    confidence_level="high",
                    risks_or_prerequisites=[
                        "Ensure sticky bar does not obstruct chat widgets or accessibility cookies.",
                        "Check that variant dropdown works seamlessly on mobile viewports.",
                    ],
                    metric_to_monitor="add_to_cart_rate",
                )
            )
            items.append(
                RecommendationItem(
                    title=f"Enhance Product Gallery with Lifestyle Images & Video for {product_name}",
                    target_stage="product_page",
                    expected_direction="increase",
                    detected_problem=(
                        f"Visitors view {product_name} but hesitate to add it to cart ({observed}% vs {baseline}%)."
                    ),
                    suggested_action=(
                        "Add 2 lifestyle photos showing real-world product usage and a short 10-second silent video demo "
                        "in the first 3 media positions."
                    ),
                    business_reason=(
                        "Increases product comprehension, reduces perceived purchase risk, and boosts purchase intent."
                    ),
                    implementation_effort="medium",
                    confidence_level="medium",
                    risks_or_prerequisites=[
                        "High-resolution assets required.",
                        "Ensure media files are compressed to prevent page speed regressions.",
                    ],
                    metric_to_monitor="add_to_cart_rate",
                )
            )

        elif leak_type == "atc_rate_decline":
            items.append(
                RecommendationItem(
                    title=f"Audit Mobile Product Page Functionality & Restock {product_name}",
                    target_stage="product_page",
                    expected_direction="increase",
                    detected_problem=(
                        f"Add-to-cart rate declined from {baseline}% to {observed}% over recent periods."
                    ),
                    suggested_action=(
                        "Audit storefront scripts for JavaScript console errors, verify Add-to-Cart button responsiveness, "
                        "and configure restock alerts on any depleted variants."
                    ),
                    business_reason=(
                        "Recovers lost conversion rate caused by potential technical friction or variant stockouts."
                    ),
                    implementation_effort="low",
                    confidence_level="high",
                    risks_or_prerequisites=[
                        "Requires review of recent Shopify theme publish history.",
                    ],
                    metric_to_monitor="add_to_cart_rate",
                )
            )

        elif leak_type == "high_atc_low_checkout":
            items.append(
                RecommendationItem(
                    title=f"Add Free Shipping Progress Bar & Express Checkout to Cart Drawer",
                    target_stage="cart",
                    expected_direction="increase",
                    detected_problem=(
                        f"Cart abandonment is high: only {observed}% of shoppers adding {product_name} reach checkout."
                    ),
                    suggested_action=(
                        "Add a dynamic progress bar in the cart drawer showing how much more to add for free shipping, "
                        "plus Shop Pay / Apple Pay 1-click buttons."
                    ),
                    business_reason=(
                        "Addresses shipping cost apprehension before checkout and reduces checkout progression friction."
                    ),
                    implementation_effort="medium",
                    confidence_level="high",
                    risks_or_prerequisites=[
                        "Store shipping threshold settings must be clearly calibrated.",
                    ],
                    metric_to_monitor="checkout_rate",
                )
            )

        elif leak_type == "low_purchase_completion":
            items.append(
                RecommendationItem(
                    title=f"Enable 1-Click Shop Pay & Display Checkout Security Guarantees",
                    target_stage="checkout",
                    expected_direction="increase",
                    detected_problem=(
                        f"Only {observed}% of initiated checkouts complete purchase for {product_name}."
                    ),
                    suggested_action=(
                        "Ensure Shop Pay, Apple Pay, and Google Pay are activated, and display trust badges "
                        "(30-day money-back guarantee, SSL security) clearly in checkout footer."
                    ),
                    business_reason=(
                        "Reducing checkout steps may help shoppers complete payment; measure purchase completion "
                        "before attributing any improvement to the change."
                    ),
                    implementation_effort="low",
                    confidence_level="high",
                    risks_or_prerequisites=[
                        "Requires Shopify Payments or compatible gateway credentials.",
                    ],
                    metric_to_monitor="purchase_rate",
                )
            )

        else:
            items.append(
                RecommendationItem(
                    title=f"Optimize Conversion Flow for {product_name}",
                    target_stage="product_page",
                    expected_direction="increase",
                    detected_problem=f"Conversion leak observed for {product_name} on {context.get('metric_affected')}.",
                    suggested_action="Review product presentation, pricing, and checkout pathway.",
                    business_reason="Aligns product experience with customer expectations to improve funnel progression.",
                    implementation_effort="medium",
                    confidence_level="medium",
                    risks_or_prerequisites=[],
                    metric_to_monitor=context.get("metric_affected", "conversion_rate"),
                )
            )

        return items
