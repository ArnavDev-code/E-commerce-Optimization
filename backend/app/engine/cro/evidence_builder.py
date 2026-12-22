"""PII-free Evidence Builder aggregating Shopify, GA4, PostHog, Google Ads, and Meta Ads signals."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, time, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ads import AdPerformanceMetric
from app.models.analytics import ExternalAnalyticsMetric, GA4Metric
from app.models.connection import DataSourceConnection
from app.models.leak import DetectedLeak
from app.models.order import Order, OrderItem
from app.models.product import Product
from app.models.merchant import Merchant
from app.models.store import ConnectedStore


class EvidenceItem(BaseModel):
    """Single verified, anonymized metric observation with explicit provenance."""

    evidence_id: str
    metric_name: str
    observed_value: str
    baseline_value: Optional[str] = None
    reporting_period: str
    source_provider: str
    entity_id: Optional[str] = None
    entity_label: Optional[str] = None
    sample_size: Optional[int] = None
    data_freshness: Optional[str] = None
    available: bool = True
    confidence: str = "medium"


class EvidencePackage(BaseModel):
    """Aggregated, PII-free evidence bundle with deterministic SHA-256 hash."""

    store_id: str
    leak_id: Optional[str] = None
    cro_category: str
    reporting_period: str
    items: List[EvidenceItem] = Field(default_factory=list)
    missing_signals: List[str] = Field(default_factory=list)
    evidence_hash: str = ""


def infer_cro_category(leak_type: str, has_ads: bool = False, has_margin_issue: bool = False) -> str:
    lt = (leak_type or "").lower()
    if "ads" in lt or has_ads:
        return "paid_acquisition"
    if "atc" in lt or "product" in lt:
        return "product_page"
    if "checkout" in lt and "purchase" not in lt:
        return "cart"
    if "purchase" in lt:
        return "checkout"
    if has_margin_issue:
        return "profitability"
    return "product_page"


class EvidenceBuilder:
    """Assembles anonymized, multi-source evidence packages without PII or raw session IDs."""

    def __init__(self, db: Session, store_id: uuid.UUID):
        self.db = db
        self.store_id = store_id

    def build_for_leak(self, leak: DetectedLeak) -> EvidencePackage:
        period_str = f"{leak.period_start.isoformat()} to {leak.period_end.isoformat()}"
        items: List[EvidenceItem] = []
        missing: List[str] = []
        leak_source = (
            "google_ads"
            if leak.leak_type.startswith("google_ads")
            else "meta_ads"
            if leak.leak_type.startswith("meta_ads")
            else "funnel_leak_detector"
        )

        # 1. Core Leak Observation
        items.append(
            EvidenceItem(
                evidence_id="EV-LEAK-001",
                metric_name=leak.metric_affected,
                observed_value=f"{float(leak.observed_value):.2f}%",
                baseline_value=f"{float(leak.baseline_value):.2f}%",
                reporting_period=period_str,
                source_provider=leak_source,
                entity_id=str(leak.product_id) if leak.product_id else "store_overall",
                entity_label=(
                    "Platform-reported conversions; not Shopify purchases"
                    if leak_source in {"google_ads", "meta_ads"}
                    else "Mobile versus desktop"
                    if leak.leak_type == "device_conversion_gap"
                    else None
                ),
                sample_size=int(leak.sample_size),
                data_freshness=leak.detected_at.isoformat() if leak.detected_at else None,
                available=True,
                confidence="high" if leak.evidence_quality == "strong" else "medium",
            )
        )

        # 2. Shopify Product, Margin & Inventory Context (never customer PII)
        has_margin_issue = False
        if leak.product_id:
            prod = self.db.execute(
                select(Product).where(Product.id == leak.product_id, Product.store_id == self.store_id)
            ).scalar_one_or_none()
            if prod:
                if prod.variants:
                    inv_qty = sum(int(v.inventory_quantity or 0) for v in prod.variants)
                    items.append(
                        EvidenceItem(
                            evidence_id="EV-SHP-INV",
                            metric_name="inventory_quantity",
                            observed_value=str(inv_qty),
                            reporting_period=period_str,
                            source_provider="shopify",
                            entity_id=str(prod.id),
                            entity_label=prod.title,
                            data_freshness=prod.synced_at.isoformat() if prod.synced_at else None,
                            available=True,
                            confidence="high",
                        )
                    )
                else:
                    missing.append("shopify_inventory")
                if prod.price and prod.unit_cost and prod.price > 0:
                    margin_pct = round(float((prod.price - prod.unit_cost) / prod.price) * 100, 1)
                    if margin_pct < 30.0:
                        has_margin_issue = True
                    items.append(
                        EvidenceItem(
                            evidence_id="EV-SHP-MARGIN",
                            metric_name="gross_margin_pct",
                            observed_value=f"{margin_pct:.1f}%",
                            reporting_period=period_str,
                            source_provider="shopify",
                            entity_id=str(prod.id),
                            entity_label=prod.title,
                            available=True,
                            confidence="high",
                        )
                    )
                else:
                    missing.append("shopify_product_cogs")
        else:
            missing.append("product_level_scope")

        # 3. Shopify commercial outcomes, grouped by native currency.
        period_start = datetime.combine(leak.period_start, time.min, tzinfo=timezone.utc)
        period_end = datetime.combine(
            leak.period_end + date.resolution, time.min, tzinfo=timezone.utc
        )
        is_demo_store = self.db.execute(
            select(Merchant.is_demo)
            .join(ConnectedStore, ConnectedStore.merchant_id == Merchant.id)
            .where(ConnectedStore.id == self.store_id)
        ).scalar_one_or_none()
        allowed_order_sources = (
            ("shopify", "demo", "manual")
            if is_demo_store
            else ("shopify", "manual")
        )
        orders = self.db.execute(
            select(Order).where(
                Order.store_id == self.store_id,
                Order.order_date >= period_start,
                Order.order_date < period_end,
                Order.cancelled_at.is_(None),
                Order.is_test.is_(False),
                Order.data_source.in_(allowed_order_sources),
            )
        ).scalars().all()
        orders_by_currency: Dict[str, List[Order]] = {}
        for order in orders:
            orders_by_currency.setdefault(order.currency or "UNKNOWN", []).append(order)
        for index, (currency, currency_orders) in enumerate(sorted(orders_by_currency.items()), start=1):
            revenue = sum((order.total_price for order in currency_orders), start=0)
            refunds = sum((order.total_refunded for order in currency_orders), start=0)
            items.append(
                EvidenceItem(
                    evidence_id=f"EV-SHP-ORD-{index:03d}",
                    metric_name="shopify_orders_revenue_and_refunds",
                    observed_value=(
                        f"{len(currency_orders)} orders; revenue {revenue} {currency}; "
                        f"refunds {refunds} {currency}"
                    ),
                    reporting_period=period_str,
                    source_provider="shopify",
                    sample_size=len(currency_orders),
                    data_freshness=max(
                        (order.synced_at for order in currency_orders if order.synced_at),
                        default=None,
                    ).isoformat()
                    if any(order.synced_at for order in currency_orders)
                    else None,
                    available=True,
                    confidence="high",
                )
            )
        if not orders:
            missing.append("shopify_order_outcomes")

        # 4. GA4 Aggregated Signals
        ga4_row = self.db.execute(
            select(
                func.sum(GA4Metric.sessions).label("sessions"),
                func.sum(GA4Metric.product_views).label("product_views"),
                func.sum(GA4Metric.add_to_carts).label("add_to_carts"),
                func.sum(GA4Metric.checkouts).label("checkouts"),
                func.sum(GA4Metric.purchases).label("purchases"),
            ).where(
                GA4Metric.store_id == self.store_id,
                GA4Metric.dimension_type == "overall",
                GA4Metric.report_date >= leak.period_start,
                GA4Metric.report_date <= leak.period_end,
            )
        ).one_or_none()
        if ga4_row and ga4_row.sessions is not None:
            items.append(
                EvidenceItem(
                    evidence_id="EV-GA4-001",
                    metric_name="ga4_sessions",
                    observed_value=str(int(ga4_row.sessions or 0)),
                    reporting_period=period_str,
                    source_provider="ga4",
                    sample_size=int(ga4_row.sessions or 0),
                    available=True,
                    confidence="high",
                )
            )
            for metric, value in (
                ("ga4_product_views", ga4_row.product_views),
                ("ga4_add_to_carts", ga4_row.add_to_carts),
                ("ga4_checkouts", ga4_row.checkouts),
                ("ga4_purchases", ga4_row.purchases),
            ):
                if value is not None:
                    items.append(
                        EvidenceItem(
                            evidence_id=f"EV-GA4-{metric.upper()}",
                            metric_name=metric,
                            observed_value=str(int(value or 0)),
                            reporting_period=period_str,
                            source_provider="ga4",
                            sample_size=int(ga4_row.sessions or 0),
                            available=True,
                            confidence="high",
                        )
                    )
        else:
            missing.append("ga4_traffic_telemetry")

        # 5. PostHog / Mixpanel Aggregated Signals
        for ext_provider, ev_prefix in (("posthog", "EV-PH"), ("mixpanel", "EV-MP")):
            ph_rows = self.db.execute(
                select(ExternalAnalyticsMetric).where(
                    ExternalAnalyticsMetric.store_id == self.store_id,
                    ExternalAnalyticsMetric.provider == ext_provider,
                    ExternalAnalyticsMetric.dimension_type == "overall",
                    ExternalAnalyticsMetric.report_date >= leak.period_start,
                    ExternalAnalyticsMetric.report_date <= leak.period_end,
                )
            ).scalars().all()
            if not ph_rows:
                continue
            for metric, suffix in (
                ("product_views", "VIEWS"),
                ("add_to_carts", "ATC"),
                ("checkouts", "CHECKOUTS"),
                ("purchases", "PURCHASES"),
                ("sessions", "SESSIONS"),
            ):
                observed = [getattr(row, metric) for row in ph_rows if getattr(row, metric) is not None]
                if observed:
                    total = sum(int(value) for value in observed)
                    items.append(
                        EvidenceItem(
                            evidence_id=f"{ev_prefix}-{suffix}",
                            metric_name=f"{ext_provider}_{metric}",
                            observed_value=str(total),
                            reporting_period=period_str,
                            source_provider=ext_provider,
                            sample_size=total if metric != "sessions" else None,
                            available=True,
                            confidence="high",
                        )
                    )

        # 6. Google Ads & Meta Ads Aggregated Campaign Signals, partitioned by
        # native currency, timezone, and attribution definition.
        ad_rows = self.db.execute(
            select(AdPerformanceMetric).where(
                AdPerformanceMetric.store_id == self.store_id,
                AdPerformanceMetric.report_date >= leak.period_start,
                AdPerformanceMetric.report_date <= leak.period_end,
                AdPerformanceMetric.ad_id == "",
            )
        ).scalars().all()

        has_ads = False
        for prov, ev_prefix in (("google_ads", "EV-GADS"), ("meta_ads", "EV-META")):
            p_rows = [r for r in ad_rows if r.provider == prov]
            if p_rows:
                has_ads = True
                groups: Dict[tuple, List[AdPerformanceMetric]] = {}
                for row in p_rows:
                    key = (
                        row.currency or "UNKNOWN",
                        row.account_timezone or "UNKNOWN",
                        row.attribution_window or "UNKNOWN",
                    )
                    groups.setdefault(key, []).append(row)
                for index, ((currency, account_timezone, attribution), grouped_rows) in enumerate(
                    sorted(groups.items()), start=1
                ):
                    spend_values = [row.spend for row in grouped_rows]
                    spend = (
                        round(sum(float(value) for value in spend_values if value is not None), 2)
                        if all(value is not None for value in spend_values)
                        else None
                    )
                    click_values = [row.clicks for row in grouped_rows]
                    clicks = (
                        sum(int(value) for value in click_values if value is not None)
                        if all(value is not None for value in click_values)
                        else None
                    )
                    impression_values = [row.impressions for row in grouped_rows]
                    impressions = (
                        sum(int(value) for value in impression_values if value is not None)
                        if all(value is not None for value in impression_values)
                        else None
                    )
                    conversion_metrics = [row.attributed_conversions for row in grouped_rows]
                    conversions = (
                        [float(value) for value in conversion_metrics if value is not None]
                        if attribution != "UNKNOWN"
                        and all(value is not None for value in conversion_metrics)
                        else []
                    )
                    conversion_value_metrics = [
                        row.attributed_conversion_value for row in grouped_rows
                    ]
                    conversion_values = (
                        [float(value) for value in conversion_value_metrics if value is not None]
                        if attribution != "UNKNOWN"
                        and all(value is not None for value in conversion_value_metrics)
                        else []
                    )
                    value_parts = []
                    if conversions:
                        value_parts.append(f"{sum(conversions):.4f} platform-attributed conversions")
                    if conversion_values:
                        value_parts.append(
                            f"{sum(conversion_values):.2f} platform-attributed value {currency}"
                        )
                    spend_observation = f"{spend:.2f} {currency}" if spend is not None else "spend unavailable"
                    clicks_observation = str(clicks) if clicks is not None else "clicks unavailable"
                    impressions_observation = (
                        str(impressions) if impressions is not None else "impressions unavailable"
                    )
                    observed_value = (
                        f"{spend_observation}; {clicks_observation} clicks / "
                        f"{impressions_observation} impressions"
                    )
                    if value_parts:
                        observed_value += "; " + "; ".join(value_parts)
                    items.append(
                        EvidenceItem(
                            evidence_id=f"{ev_prefix}-{index:03d}",
                            metric_name=f"{prov}_spend_clicks_and_attribution",
                            observed_value=observed_value,
                            reporting_period=period_str,
                            source_provider=prov,
                            entity_label=f"{currency}; timezone {account_timezone}; attribution {attribution}",
                            sample_size=clicks,
                            data_freshness=max(
                                (row.updated_at for row in grouped_rows if row.updated_at),
                                default=None,
                            ).isoformat()
                            if any(row.updated_at for row in grouped_rows)
                            else None,
                            available=True,
                            confidence="high" if clicks is not None and clicks >= 50 else "medium",
                        )
                    )

        if not has_ads:
            missing.append("paid_acquisition_ad_spend")
        else:
            missing.append("paid_campaign_landing_page_mapping")

        # 7. Latest snapshots from store apps (aggregates only).
        for connection in self.db.execute(
            select(DataSourceConnection).where(
                DataSourceConnection.store_id == self.store_id,
                DataSourceConnection.provider.in_(("klaviyo", "judgeme", "clarity")),
                DataSourceConnection.connection_status == "connected",
            ).order_by(DataSourceConnection.provider)
        ).scalars():
            snapshot = (connection.config_json or {}).get("snapshot") or {}
            groups = [("store", snapshot.get("store") or {})]
            if leak.product_id:
                groups.append(
                    ("product", (snapshot.get("products") or {}).get(str(leak.product_id)) or {}))
            for scope, values in groups:
                for name, value in values.items():
                    items.append(EvidenceItem(
                        evidence_id=f"EV-{connection.provider}-{scope}-{name}".upper().replace(" ", "-"),
                        metric_name=f"{connection.provider}_{scope}_{name}".replace(" ", "_"),
                        observed_value=str(value),
                        reporting_period=f"as of {snapshot.get('as_of', 'last sync')}",
                        source_provider=connection.provider,
                        entity_id=str(leak.product_id) if scope == "product" else "store_overall",
                        available=True,
                        confidence="medium",
                    ))

        cro_cat = infer_cro_category(leak.leak_type, has_ads=False, has_margin_issue=has_margin_issue)
        pkg = EvidencePackage(
            store_id=str(self.store_id),
            leak_id=str(leak.id),
            cro_category=cro_cat,
            reporting_period=period_str,
            items=items,
            missing_signals=missing,
        )
        canonical = json.dumps(
            {
                "leak_id": pkg.leak_id,
                "cro_category": pkg.cro_category,
                "items": [i.model_dump() for i in pkg.items],
                "missing_signals": pkg.missing_signals,
            },
            sort_keys=True,
        )
        pkg.evidence_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return pkg
