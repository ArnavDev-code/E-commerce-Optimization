"""Deterministic analytics computation engine using SQL and Pandas.

All business metrics are strictly calculated from underlying events, orders,
and inventory levels. No metrics are hallucinated or hardcoded.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.event import StorefrontEvent
from app.models.order import Order, OrderItem
from app.models.product import Product, ProductVariant
from app.models.analytics import ExternalAnalyticsMetric, GA4Metric
from app.models.ads import AdPerformanceMetric
from app.models.connection import DataSourceConnection
from app.models.leak import DetectedLeak, Recommendation
from app.models.merchant import Merchant
from app.models.store import ConnectedStore
from app.schemas.analytics import (
    AdCampaignPerformance,
    AdDailyTrendPoint,
    AdPlatformSummary,
    AdsAnalyticsResponse,
    AnalyticsOverviewResponse,
    DailyTrendPoint,
    DashboardKpiSet,
    DashboardLeakSeverityBreakdown,
    DashboardLeakSummary,
    DashboardOverviewResponse,
    DashboardProductIntelligence,
    DashboardRecommendationSummary,
    DataCoverage,
    DetectedLeakResponse,
    FunnelAnalyticsResponse,
    FunnelStageMetric,
    IntegrationHealthItem,
    KpiMetricValue,
    SegmentBreakdown,
)


# Product analytics tools that store daily behavior in ExternalAnalyticsMetric.
EXTERNAL_BEHAVIOR_PROVIDERS = ("posthog", "mixpanel")


class AnalyticsEngine:
    """Calculates e-commerce conversion funnels, financial efficiency, and segmentations."""

    def __init__(self, db: Session, store_id: uuid.UUID):
        self.db = db
        self.store_id = store_id

    def _external_rows(
        self,
        start_date: date,
        end_date: date,
        data_source: Optional[str] = None,
        overall_only: bool = True,
    ) -> tuple[Optional[str], List[ExternalAnalyticsMetric]]:
        """Rows from the requested product-analytics provider, else the first with data."""
        candidates = (
            (data_source,) if data_source in EXTERNAL_BEHAVIOR_PROVIDERS
            else EXTERNAL_BEHAVIOR_PROVIDERS
        )
        for provider in candidates:
            stmt = select(ExternalAnalyticsMetric).where(
                ExternalAnalyticsMetric.store_id == self.store_id,
                ExternalAnalyticsMetric.provider == provider,
                ExternalAnalyticsMetric.report_date >= start_date,
                ExternalAnalyticsMetric.report_date <= end_date,
            )
            if overall_only:
                stmt = stmt.where(ExternalAnalyticsMetric.dimension_type == "overall")
            rows = list(self.db.execute(stmt).scalars().all())
            if rows:
                return provider, rows
        return None, []

    def compute_overview_kpis(
        self, start_date: date, end_date: date, data_source: Optional[str] = None
    ) -> AnalyticsOverviewResponse:
        """Compute store-level aggregate KPIs from underlying storefront events, orders, or GA4 metrics."""
        start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)

        # 1. Total unique sessions & event counts from storefront_events
        events_stmt = (
            select(
                StorefrontEvent.event_type,
                func.count(StorefrontEvent.id).label("count"),
                func.count(func.distinct(StorefrontEvent.session_id)).label("unique_sessions"),
            )
            .where(
                StorefrontEvent.store_id == self.store_id,
                StorefrontEvent.event_timestamp >= start_dt,
                StorefrontEvent.event_timestamp <= end_dt,
            )
            .group_by(StorefrontEvent.event_type)
        )
        event_counts = {row.event_type: row.count for row in self.db.execute(events_stmt).all()}

        total_views = event_counts.get("product_viewed", 0)
        total_atcs = event_counts.get("product_added_to_cart", 0)
        total_purchases_from_events = event_counts.get("checkout_completed", 0)

        # Total distinct sessions across all events
        total_sessions = (
            self.db.execute(
                select(func.count(func.distinct(StorefrontEvent.session_id))).where(
                    StorefrontEvent.store_id == self.store_id,
                    StorefrontEvent.event_timestamp >= start_dt,
                    StorefrontEvent.event_timestamp <= end_dt,
                )
            ).scalar()
            or 0
        )

        effective_source = "pixel"
        sessions_avail = total_sessions > 0
        views_avail = total_views > 0
        atcs_avail = total_atcs > 0
        checkouts_avail = event_counts.get("checkout_started", 0) > 0

        # Check GA4 metrics if requested or if pixel events are absent
        if data_source == "ga4" or (data_source in (None, "auto") and total_views == 0 and total_sessions == 0):
            ga4_stmt = (
                select(
                    func.sum(GA4Metric.sessions).label("sessions"),
                    func.sum(GA4Metric.page_views).label("page_views"),
                    func.sum(GA4Metric.product_views).label("product_views"),
                    func.sum(GA4Metric.add_to_carts).label("add_to_carts"),
                    func.sum(GA4Metric.checkouts).label("checkouts"),
                )
                .where(
                    GA4Metric.store_id == self.store_id,
                    GA4Metric.dimension_type == "overall",
                    GA4Metric.report_date >= start_date,
                    GA4Metric.report_date <= end_date,
                )
            )
            ga4_row = self.db.execute(ga4_stmt).one_or_none()
            if ga4_row and ga4_row.sessions is not None:
                total_sessions = int(ga4_row.sessions or 0)
                total_views = int(ga4_row.product_views or ga4_row.page_views or 0)
                total_atcs = int(ga4_row.add_to_carts or 0)
                effective_source = "ga4"
                sessions_avail = total_sessions > 0
                views_avail = total_views > 0
                atcs_avail = total_atcs > 0
                checkouts_avail = int(ga4_row.checkouts or 0) > 0

        # Check External provider (e.g. PostHog) if requested or if pixel & GA4 are absent
        if data_source in EXTERNAL_BEHAVIOR_PROVIDERS or (
            data_source in (None, "auto")
            and effective_source == "pixel"
            and total_views == 0
            and total_sessions == 0
        ):
            ext_provider, ext_rows = self._external_rows(start_date, end_date, data_source)
            if ext_rows:
                sess_vals = [r.sessions for r in ext_rows if r.sessions is not None]
                pv_vals = [r.product_views for r in ext_rows if r.product_views is not None]
                pg_vals = [r.page_views for r in ext_rows if r.page_views is not None]
                atc_vals = [r.add_to_carts for r in ext_rows if r.add_to_carts is not None]
                chk_vals = [r.checkouts for r in ext_rows if r.checkouts is not None]

                total_sessions = sum(sess_vals) if sess_vals else 0
                total_views = sum(pv_vals) if pv_vals else (sum(pg_vals) if pg_vals else 0)
                total_atcs = sum(atc_vals) if atc_vals else 0
                effective_source = ext_provider
                sessions_avail = bool(sess_vals)
                views_avail = bool(pv_vals or pg_vals)
                atcs_avail = bool(atc_vals)
                checkouts_avail = bool(chk_vals)

        if data_source == "shopify":
            total_sessions = 0
            total_views = 0
            total_atcs = 0
            effective_source = "shopify"
            sessions_avail = False
            views_avail = False
            atcs_avail = False
            checkouts_avail = False

        # 2. Financial totals strictly from Orders (Shopify is authoritative)
        orders_stmt = select(
            func.count(Order.id).label("order_count"),
            func.coalesce(func.sum(Order.total_price), 0).label("total_revenue"),
        ).where(
            Order.store_id == self.store_id,
            Order.order_date >= start_dt,
            Order.order_date <= end_dt,
        )
        order_res = self.db.execute(orders_stmt).one()
        total_orders = order_res.order_count or 0
        revenue = Decimal(str(round(order_res.total_revenue, 2)))

        aov = Decimal("0.00")
        if total_orders > 0:
            aov = Decimal(str(round(revenue / total_orders, 2)))

        # Overall conversion rate = orders / sessions * 100 (or purchases / views if sessions = 0)
        overall_conversion_rate = Decimal("0.00")
        denom = total_sessions if total_sessions > 0 else total_views
        if denom > 0:
            overall_conversion_rate = Decimal(
                str(round((total_orders / denom) * 100, 2))
            )

        # 3. Calculate Gross Profit from order items where unit_cost is present
        profit_stmt = (
            select(
                OrderItem.quantity,
                OrderItem.price,
                Product.unit_cost,
            )
            .join(Order, Order.id == OrderItem.order_id)
            .outerjoin(Product, Product.id == OrderItem.product_id)
            .where(
                Order.store_id == self.store_id,
                Order.order_date >= start_dt,
                Order.order_date <= end_dt,
            )
        )
        item_rows = self.db.execute(profit_stmt).all()

        gross_profit = None
        gross_profit_per_visitor = None

        if item_rows:
            # Check if unit costs are available
            items_with_cost = [r for r in item_rows if r.unit_cost is not None]
            if items_with_cost:
                total_margin = sum(
                    (r.price - r.unit_cost) * r.quantity for r in items_with_cost
                )
                gross_profit = Decimal(str(round(total_margin, 2)))
                if total_views > 0:
                    gross_profit_per_visitor = Decimal(
                        str(round(gross_profit / total_views, 4))
                    )

        # Count active detected leaks
        from app.models.leak import DetectedLeak
        leaks_count = (
            self.db.execute(
                select(func.count(DetectedLeak.id)).where(
                    DetectedLeak.store_id == self.store_id,
                    DetectedLeak.status.in_(["new", "reviewed"]),
                )
            ).scalar()
            or 0
        )

        available_sources = self._get_available_sources(start_date, end_date)
        missing_metrics = []
        if not sessions_avail:
            missing_metrics.append("sessions")
        if not views_avail:
            missing_metrics.append("product_views")
        if not atcs_avail:
            missing_metrics.append("add_to_carts")
        if not checkouts_avail:
            missing_metrics.append("checkouts")

        return AnalyticsOverviewResponse(
            period_start=start_date,
            period_end=end_date,
            total_sessions=total_sessions,
            total_views=total_views,
            total_add_to_carts=total_atcs,
            total_orders=total_orders,
            revenue=revenue,
            aov=aov,
            overall_conversion_rate=overall_conversion_rate,
            gross_profit=gross_profit,
            gross_profit_per_visitor=gross_profit_per_visitor,
            detected_leaks_count=leaks_count,
            data_source=effective_source,
            data_coverage=DataCoverage(
                analytics_source=effective_source,
                commerce_source="shopify",
                available_sources=available_sources,
                sessions_available=sessions_avail,
                product_views_available=views_avail,
                add_to_carts_available=atcs_avail,
                checkouts_available=checkouts_avail,
                missing_metrics=missing_metrics,
            ),
        )

    def _get_available_sources(self, start_date: date, end_date: date) -> List[str]:
        """List which data sources have records in the requested date window."""
        start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)
        sources: List[str] = []

        has_orders = self.db.execute(
            select(Order.id).where(
                Order.store_id == self.store_id,
                Order.order_date >= start_dt,
                Order.order_date <= end_dt,
            ).limit(1)
        ).first()
        if has_orders:
            sources.append("shopify")

        has_pixel = self.db.execute(
            select(StorefrontEvent.id).where(
                StorefrontEvent.store_id == self.store_id,
                StorefrontEvent.event_timestamp >= start_dt,
                StorefrontEvent.event_timestamp <= end_dt,
            ).limit(1)
        ).first()
        if has_pixel:
            sources.append("pixel")

        has_ga4 = self.db.execute(
            select(GA4Metric.id).where(
                GA4Metric.store_id == self.store_id,
                GA4Metric.report_date >= start_date,
                GA4Metric.report_date <= end_date,
            ).limit(1)
        ).first()
        if has_ga4:
            sources.append("ga4")

        ext_providers = self.db.execute(
            select(ExternalAnalyticsMetric.provider).where(
                ExternalAnalyticsMetric.store_id == self.store_id,
                ExternalAnalyticsMetric.report_date >= start_date,
                ExternalAnalyticsMetric.report_date <= end_date,
            ).distinct()
        ).scalars().all()
        for prov in ext_providers:
            if prov not in sources:
                sources.append(prov)

        return sources

    def compute_funnel_breakdown(
        self, start_date: date, end_date: date, data_source: Optional[str] = None
    ) -> FunnelAnalyticsResponse:
        """Compute the full 4-stage funnel (Views -> ATCs -> Checkouts -> Purchases) + segments."""
        start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)

        events_stmt = (
            select(
                StorefrontEvent.event_type,
                StorefrontEvent.device_category,
                StorefrontEvent.traffic_source,
            ).where(
                StorefrontEvent.store_id == self.store_id,
                StorefrontEvent.event_timestamp >= start_dt,
                StorefrontEvent.event_timestamp <= end_dt,
            )
        )
        raw_events = self.db.execute(events_stmt).all()

        # Check if GA4 data should be used
        if data_source == "ga4" or (not raw_events and data_source in (None, "auto")):
            ga4_stmt = (
                select(GA4Metric).where(
                    GA4Metric.store_id == self.store_id,
                    GA4Metric.report_date >= start_date,
                    GA4Metric.report_date <= end_date,
                )
            )
            ga4_records = self.db.execute(ga4_stmt).scalars().all()
            if ga4_records:
                return self._compute_ga4_funnel(start_date, end_date, ga4_records)

        # Check if PostHog / external provider data should be used
        if data_source in EXTERNAL_BEHAVIOR_PROVIDERS or (not raw_events and data_source in (None, "auto")):
            ext_provider, ext_records = self._external_rows(
                start_date, end_date, data_source, overall_only=False
            )
            if ext_records:
                return self._compute_external_funnel(ext_provider, start_date, end_date, ext_records)

        if not raw_events:
            return FunnelAnalyticsResponse(
                period_start=start_date,
                period_end=end_date,
                stages=[
                    FunnelStageMetric(stage="Product Views", count=0, conversion_rate=Decimal("100.0")),
                    FunnelStageMetric(stage="Add to Cart", count=0, conversion_rate=Decimal("0.0")),
                    FunnelStageMetric(stage="Checkout Started", count=0, conversion_rate=Decimal("0.0")),
                    FunnelStageMetric(stage="Purchases", count=0, conversion_rate=Decimal("0.0")),
                ],
                device_breakdown=[],
                source_breakdown=[],
            )

        df = pd.DataFrame(
            [
                {
                    "event_type": r.event_type,
                    "device": r.device_category or "unknown",
                    "source": r.traffic_source or "unknown",
                }
                for r in raw_events
            ]
        )

        # Stage counts
        v_count = int((df["event_type"] == "product_viewed").sum())
        a_count = int((df["event_type"] == "product_added_to_cart").sum())
        c_count = int((df["event_type"] == "checkout_started").sum())
        p_count = int((df["event_type"] == "checkout_completed").sum())

        atc_rate = Decimal(str(round((a_count / v_count * 100), 2))) if v_count > 0 else Decimal("0.00")
        chk_rate = Decimal(str(round((c_count / a_count * 100), 2))) if a_count > 0 else Decimal("0.00")
        pur_rate = Decimal(str(round((p_count / c_count * 100), 2))) if c_count > 0 else Decimal("0.00")

        stages = [
            FunnelStageMetric(
                stage="Product Views",
                count=v_count,
                conversion_rate=Decimal("100.00"),
                dropoff_rate=Decimal(str(round(100.0 - float(atc_rate), 2))),
            ),
            FunnelStageMetric(
                stage="Add to Cart",
                count=a_count,
                conversion_rate=atc_rate,
                dropoff_rate=Decimal(str(round(100.0 - float(chk_rate), 2))),
            ),
            FunnelStageMetric(
                stage="Checkout Started",
                count=c_count,
                conversion_rate=chk_rate,
                dropoff_rate=Decimal(str(round(100.0 - float(pur_rate), 2))),
            ),
            FunnelStageMetric(
                stage="Purchases Completed",
                count=p_count,
                conversion_rate=pur_rate,
                dropoff_rate=Decimal("0.00"),
            ),
        ]

        # Device Breakdown
        device_breakdown: List[SegmentBreakdown] = []
        for dev, group in df.groupby("device"):
            d_views = int((group["event_type"] == "product_viewed").sum())
            d_atcs = int((group["event_type"] == "product_added_to_cart").sum())
            d_purs = int((group["event_type"] == "checkout_completed").sum())

            d_atc_rate = Decimal(str(round((d_atcs / d_views * 100), 2))) if d_views > 0 else Decimal("0.00")
            d_conv = Decimal(str(round((d_purs / d_views * 100), 2))) if d_views > 0 else Decimal("0.00")

            device_breakdown.append(
                SegmentBreakdown(
                    segment_value=str(dev).capitalize(),
                    views=d_views,
                    add_to_carts=d_atcs,
                    add_to_cart_rate=d_atc_rate,
                    purchases=d_purs,
                    conversion_rate=d_conv,
                    revenue=Decimal("0.00"),
                )
            )

        # Traffic Source Breakdown
        source_breakdown: List[SegmentBreakdown] = []
        for src, group in df.groupby("source"):
            s_views = int((group["event_type"] == "product_viewed").sum())
            s_atcs = int((group["event_type"] == "product_added_to_cart").sum())
            s_purs = int((group["event_type"] == "checkout_completed").sum())

            s_atc_rate = Decimal(str(round((s_atcs / s_views * 100), 2))) if s_views > 0 else Decimal("0.00")
            s_conv = Decimal(str(round((s_purs / s_views * 100), 2))) if s_views > 0 else Decimal("0.00")

            source_breakdown.append(
                SegmentBreakdown(
                    segment_value=str(src).replace("_", " ").title(),
                    views=s_views,
                    add_to_carts=s_atcs,
                    add_to_cart_rate=s_atc_rate,
                    purchases=s_purs,
                    conversion_rate=s_conv,
                    revenue=Decimal("0.00"),
                )
            )

        return FunnelAnalyticsResponse(
            period_start=start_date,
            period_end=end_date,
            data_source="pixel",
            stages=stages,
            device_breakdown=sorted(device_breakdown, key=lambda x: x.views, reverse=True),
            source_breakdown=sorted(source_breakdown, key=lambda x: x.views, reverse=True),
        )

    def _compute_ga4_funnel(
        self, start_date: date, end_date: date, ga4_records: List[GA4Metric]
    ) -> FunnelAnalyticsResponse:
        """Calculate funnel progression and segmentations from GA4 metrics."""
        overall_records = [r for r in ga4_records if r.dimension_type == "overall"]

        v_count = sum(r.product_views or r.page_views or r.sessions for r in overall_records)
        a_count = sum(r.add_to_carts for r in overall_records)
        c_count = sum(r.checkouts for r in overall_records)
        p_count = sum(r.purchases for r in overall_records)

        atc_rate = Decimal(str(round((a_count / v_count * 100), 2))) if v_count > 0 else Decimal("0.00")
        chk_rate = Decimal(str(round((c_count / a_count * 100), 2))) if a_count > 0 else Decimal("0.00")
        pur_rate = Decimal(str(round((p_count / c_count * 100), 2))) if c_count > 0 else Decimal("0.00")

        stages = [
            FunnelStageMetric(
                stage="Product Views",
                count=v_count,
                conversion_rate=Decimal("100.00"),
                dropoff_rate=Decimal(str(round(100.0 - float(atc_rate), 2))),
                data_source="ga4",
            ),
            FunnelStageMetric(
                stage="Add to Cart",
                count=a_count,
                conversion_rate=atc_rate,
                dropoff_rate=Decimal(str(round(100.0 - float(chk_rate), 2))),
                data_source="ga4",
            ),
            FunnelStageMetric(
                stage="Checkout Started",
                count=c_count,
                conversion_rate=chk_rate,
                dropoff_rate=Decimal(str(round(100.0 - float(pur_rate), 2))),
                data_source="ga4",
            ),
            FunnelStageMetric(
                stage="Purchases Completed",
                count=p_count,
                conversion_rate=pur_rate,
                dropoff_rate=Decimal("0.00"),
                data_source="ga4",
            ),
        ]

        # Device breakdown
        device_map: Dict[str, Dict[str, Any]] = {}
        for r in ga4_records:
            if r.dimension_type == "device" and r.dimension_value:
                dev = r.dimension_value
                if dev not in device_map:
                    device_map[dev] = {"views": 0, "atcs": 0, "purs": 0, "rev": Decimal("0.00")}
                device_map[dev]["views"] += (r.product_views or r.page_views or r.sessions)
                device_map[dev]["atcs"] += r.add_to_carts
                device_map[dev]["purs"] += r.purchases
                device_map[dev]["rev"] += r.revenue

        device_breakdown: List[SegmentBreakdown] = []
        for dev, vals in device_map.items():
            d_views = vals["views"]
            d_atcs = vals["atcs"]
            d_purs = vals["purs"]
            d_atc_rate = Decimal(str(round((d_atcs / d_views * 100), 2))) if d_views > 0 else Decimal("0.00")
            d_conv = Decimal(str(round((d_purs / d_views * 100), 2))) if d_views > 0 else Decimal("0.00")
            device_breakdown.append(
                SegmentBreakdown(
                    segment_value=dev.capitalize(),
                    views=d_views,
                    add_to_carts=d_atcs,
                    add_to_cart_rate=d_atc_rate,
                    purchases=d_purs,
                    conversion_rate=d_conv,
                    revenue=vals["rev"],
                )
            )

        # Source breakdown
        source_map: Dict[str, Dict[str, Any]] = {}
        for r in ga4_records:
            if r.dimension_type == "source" and r.dimension_value:
                src = r.dimension_value
                if src not in source_map:
                    source_map[src] = {"views": 0, "atcs": 0, "purs": 0, "rev": Decimal("0.00")}
                source_map[src]["views"] += (r.product_views or r.page_views or r.sessions)
                source_map[src]["atcs"] += r.add_to_carts
                source_map[src]["purs"] += r.purchases
                source_map[src]["rev"] += r.revenue

        source_breakdown: List[SegmentBreakdown] = []
        for src, vals in source_map.items():
            s_views = vals["views"]
            s_atcs = vals["atcs"]
            s_purs = vals["purs"]
            s_atc_rate = Decimal(str(round((s_atcs / s_views * 100), 2))) if s_views > 0 else Decimal("0.00")
            s_conv = Decimal(str(round((s_purs / s_views * 100), 2))) if s_views > 0 else Decimal("0.00")
            source_breakdown.append(
                SegmentBreakdown(
                    segment_value=src.replace("_", " ").title(),
                    views=s_views,
                    add_to_carts=s_atcs,
                    add_to_cart_rate=s_atc_rate,
                    purchases=s_purs,
                    conversion_rate=s_conv,
                    revenue=vals["rev"],
                )
            )

        return FunnelAnalyticsResponse(
            period_start=start_date,
            period_end=end_date,
            data_source="ga4",
            stages=stages,
            device_breakdown=sorted(device_breakdown, key=lambda x: x.views, reverse=True),
            source_breakdown=sorted(source_breakdown, key=lambda x: x.views, reverse=True),
        )

    def _compute_external_funnel(
        self,
        provider: str,
        start_date: date,
        end_date: date,
        records: List[ExternalAnalyticsMetric],
    ) -> FunnelAnalyticsResponse:
        """Calculate funnel progression and segmentations from external provider metrics.

        Preserves missing/untracked stages as unavailable (available=False) rather than
        fabricating zeros, while keeping Shopify authoritative for actual order counts.
        """
        overall = [r for r in records if r.dimension_type == "overall"]
        pv_vals = [r.product_views for r in overall if r.product_views is not None]
        pg_vals = [r.page_views for r in overall if r.page_views is not None]
        atc_vals = [r.add_to_carts for r in overall if r.add_to_carts is not None]
        chk_vals = [r.checkouts for r in overall if r.checkouts is not None]
        sess_vals = [r.sessions for r in overall if r.sessions is not None]

        views_avail = bool(pv_vals or pg_vals)
        atcs_avail = bool(atc_vals)
        chk_avail = bool(chk_vals)
        sessions_avail = bool(sess_vals)

        v_count = sum(pv_vals) if pv_vals else (sum(pg_vals) if pg_vals else 0)
        a_count = sum(atc_vals) if atc_vals else 0
        c_count = sum(chk_vals) if chk_vals else 0

        # Shopify remains authoritative for actual completed orders
        start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)
        p_count = (
            self.db.execute(
                select(func.count(Order.id)).where(
                    Order.store_id == self.store_id,
                    Order.order_date >= start_dt,
                    Order.order_date <= end_dt,
                )
            ).scalar()
            or 0
        )

        atc_rate = (
            Decimal(str(round((a_count / v_count * 100), 2)))
            if (views_avail and atcs_avail and v_count > 0)
            else None
        )
        chk_rate = (
            Decimal(str(round((c_count / a_count * 100), 2)))
            if (atcs_avail and chk_avail and a_count > 0)
            else None
        )
        pur_rate = (
            Decimal(str(round((p_count / c_count * 100), 2)))
            if (chk_avail and c_count > 0)
            else None
        )

        stages = [
            FunnelStageMetric(
                stage="Product Views",
                count=v_count,
                conversion_rate=Decimal("100.00") if views_avail else None,
                dropoff_rate=Decimal(str(round(100.0 - float(atc_rate), 2))) if atc_rate is not None else None,
                data_source=provider,
                available=views_avail,
            ),
            FunnelStageMetric(
                stage="Add to Cart",
                count=a_count,
                conversion_rate=atc_rate,
                dropoff_rate=Decimal(str(round(100.0 - float(chk_rate), 2))) if chk_rate is not None else None,
                data_source=provider,
                available=atcs_avail,
            ),
            FunnelStageMetric(
                stage="Checkout Started",
                count=c_count,
                conversion_rate=chk_rate,
                dropoff_rate=Decimal(str(round(100.0 - float(pur_rate), 2))) if pur_rate is not None else None,
                data_source=provider,
                available=chk_avail,
            ),
            FunnelStageMetric(
                stage="Purchases Completed",
                count=p_count,
                conversion_rate=pur_rate,
                dropoff_rate=Decimal("0.00"),
                data_source="shopify",
                available=True,
            ),
        ]

        def _aggregate_segment(dim_type: str) -> List[SegmentBreakdown]:
            seg_map: Dict[str, Dict[str, int]] = {}
            for r in records:
                if r.dimension_type == dim_type and r.dimension_value:
                    key = r.dimension_value
                    if key not in seg_map:
                        seg_map[key] = {"views": 0, "atcs": 0, "purs": 0}
                    seg_map[key]["views"] += (r.product_views or r.page_views or r.sessions or 0)
                    seg_map[key]["atcs"] += (r.add_to_carts or 0)
                    seg_map[key]["purs"] += (r.purchases or 0)

            out: List[SegmentBreakdown] = []
            for seg_val, vals in seg_map.items():
                d_v, d_a, d_p = vals["views"], vals["atcs"], vals["purs"]
                out.append(
                    SegmentBreakdown(
                        segment_value=seg_val.capitalize() if dim_type == "device" else seg_val,
                        views=d_v,
                        add_to_carts=d_a,
                        add_to_cart_rate=Decimal(str(round((d_a / d_v * 100), 2))) if d_v > 0 else Decimal("0.00"),
                        purchases=d_p,
                        conversion_rate=Decimal(str(round((d_p / d_v * 100), 2))) if d_v > 0 else Decimal("0.00"),
                        revenue=Decimal("0.00"),
                    )
                )
            return sorted(out, key=lambda x: x.views, reverse=True)

        missing_metrics = []
        if not sessions_avail:
            missing_metrics.append("sessions")
        if not views_avail:
            missing_metrics.append("product_views")
        if not atcs_avail:
            missing_metrics.append("add_to_carts")
        if not chk_avail:
            missing_metrics.append("checkouts")

        return FunnelAnalyticsResponse(
            period_start=start_date,
            period_end=end_date,
            data_source=provider,
            stages=stages,
            device_breakdown=_aggregate_segment("device"),
            source_breakdown=_aggregate_segment("source"),
            data_coverage=DataCoverage(
                analytics_source=provider,
                commerce_source="shopify",
                available_sources=self._get_available_sources(start_date, end_date),
                sessions_available=sessions_avail,
                product_views_available=views_avail,
                add_to_carts_available=atcs_avail,
                checkouts_available=chk_avail,
                missing_metrics=missing_metrics,
            ),
        )

    def compute_product_metrics_table(
        self, start_date: date, end_date: date
    ) -> List[Dict[str, Any]]:
        """Calculate per-product views, cart additions, orders, conversion rate, and revenue."""
        start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)

        # Fetch products
        prods = (
            self.db.execute(
                select(Product)
                .where(Product.store_id == self.store_id)
                .order_by(Product.title)
            )
            .scalars()
            .all()
        )

        # Aggregate events per product
        events_stmt = (
            select(
                StorefrontEvent.shopify_product_id,
                StorefrontEvent.event_type,
                func.count(StorefrontEvent.id).label("cnt"),
            )
            .where(
                StorefrontEvent.store_id == self.store_id,
                StorefrontEvent.event_timestamp >= start_dt,
                StorefrontEvent.event_timestamp <= end_dt,
            )
            .group_by(StorefrontEvent.shopify_product_id, StorefrontEvent.event_type)
        )
        counts = {}
        for row in self.db.execute(events_stmt).all():
            counts[(row.shopify_product_id, row.event_type)] = row.cnt

        # Aggregate order item sales per product
        sales_stmt = (
            select(
                OrderItem.product_id,
                func.sum(OrderItem.quantity).label("units_sold"),
                func.sum(OrderItem.price * OrderItem.quantity).label("gross_revenue"),
            )
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                Order.store_id == self.store_id,
                Order.order_date >= start_dt,
                Order.order_date <= end_dt,
            )
            .group_by(OrderItem.product_id)
        )
        sales = {r.product_id: (r.units_sold or 0, r.gross_revenue or Decimal("0.00")) for r in self.db.execute(sales_stmt).all()}

        # Without storefront-pixel events, use one analytics provider's product
        # data: whichever saw the most views. Providers are never added together.
        external: Dict[uuid.UUID, Dict[str, Optional[int]]] = {}
        external_source: Optional[str] = None
        if not counts:
            by_provider: Dict[str, Dict[uuid.UUID, Dict[str, Optional[int]]]] = {}
            for metric in self.db.execute(
                select(ExternalAnalyticsMetric).where(
                    ExternalAnalyticsMetric.store_id == self.store_id,
                    ExternalAnalyticsMetric.dimension_type == "product",
                    ExternalAnalyticsMetric.mapping_level == "product_mapped",
                    ExternalAnalyticsMetric.product_id.is_not(None),
                    ExternalAnalyticsMetric.report_date >= start_date,
                    ExternalAnalyticsMetric.report_date <= end_date,
                )
            ).scalars():
                totals = by_provider.setdefault(metric.provider, {}).setdefault(
                    metric.product_id,
                    {"views": None, "atcs": None, "checkouts": None, "purchases": None})
                for key, value in (("views", metric.product_views), ("atcs", metric.add_to_carts),
                                   ("checkouts", metric.checkouts), ("purchases", metric.purchases)):
                    if value is not None:
                        totals[key] = (totals[key] or 0) + value
            if by_provider:
                external_source = max(by_provider, key=lambda name: sum(
                    totals["views"] or 0 for totals in by_provider[name].values()))
                external = by_provider[external_source]

        results = []
        for p in prods:
            v = counts.get((p.shopify_product_id, "product_viewed"), 0)
            a = counts.get((p.shopify_product_id, "product_added_to_cart"), 0)
            # "_item" rows are the 2nd+ products of one checkout (see api/pixel.py).
            c = counts.get((p.shopify_product_id, "checkout_started"), 0) + counts.get(
                (p.shopify_product_id, "checkout_started_item"), 0)
            pur = counts.get((p.shopify_product_id, "checkout_completed"), 0) + counts.get(
                (p.shopify_product_id, "checkout_completed_item"), 0)

            units_sold, prod_rev = sales.get(p.id, (0, Decimal("0.00")))
            if units_sold == 0 and pur > 0 and p.id not in external:
                units_sold = pur
                prod_rev = Decimal(str(round(pur * float(p.price or 0), 2)))

            checkouts_measured = atcs_measured = purchases_measured = True
            if p.id in external:
                totals = external[p.id]
                v, a, c, pur = (totals[key] or 0 for key in ("views", "atcs", "checkouts", "purchases"))
                atcs_measured = totals["atcs"] is not None
                checkouts_measured = totals["checkouts"] is not None
                purchases_measured = totals["purchases"] is not None

            atc_rate = Decimal(str(round((a / v * 100), 2))) if v > 0 and atcs_measured else None
            chk_rate = Decimal(str(round((c / a * 100), 2))) if a > 0 and checkouts_measured else None
            pur_rate = (Decimal(str(round((pur / c * 100), 2)))
                        if c > 0 and purchases_measured else None)

            gross_margin_pct = None
            if p.price and p.unit_cost and p.price > 0:
                gross_margin_pct = Decimal(str(round(((p.price - p.unit_cost) / p.price) * 100, 1)))

            results.append({
                "product": p,
                "views": v,
                "add_to_carts": a,
                "add_to_cart_rate": atc_rate,
                "checkout_starts": c,
                "checkout_rate": chk_rate,
                "purchases": units_sold,
                "purchase_rate": pur_rate,
                "revenue": prod_rev,
                "gross_margin_pct": gross_margin_pct,
                "views_source": external_source if p.id in external else None,
            })

        return results

    def _compute_period_snapshot(
        self,
        start_date: date,
        end_date: date,
        data_source: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Compute deterministic commerce + behavioral snapshot for a single date window."""
        start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)

        # 1. Behavioral traffic snapshot (source-separated)
        events_stmt = (
            select(
                StorefrontEvent.event_type,
                func.count(StorefrontEvent.id).label("count"),
            )
            .where(
                StorefrontEvent.store_id == self.store_id,
                StorefrontEvent.event_timestamp >= start_dt,
                StorefrontEvent.event_timestamp <= end_dt,
            )
            .group_by(StorefrontEvent.event_type)
        )
        event_counts = {row.event_type: row.count for row in self.db.execute(events_stmt).all()}
        pixel_sessions = (
            self.db.execute(
                select(func.count(func.distinct(StorefrontEvent.session_id))).where(
                    StorefrontEvent.store_id == self.store_id,
                    StorefrontEvent.event_timestamp >= start_dt,
                    StorefrontEvent.event_timestamp <= end_dt,
                )
            ).scalar()
            or 0
        )

        views = int(event_counts.get("product_viewed", 0))
        atcs = int(event_counts.get("product_added_to_cart", 0))
        checkouts = int(event_counts.get("checkout_started", 0))
        sessions = int(pixel_sessions)
        effective_source = "pixel"
        sessions_avail = sessions > 0
        views_avail = views > 0
        atcs_avail = atcs > 0
        checkouts_avail = checkouts > 0

        if data_source == "ga4" or (
            data_source in (None, "auto") and not sessions_avail and not views_avail
        ):
            ga4_row = self.db.execute(
                select(
                    func.sum(GA4Metric.sessions).label("sessions"),
                    func.sum(GA4Metric.page_views).label("page_views"),
                    func.sum(GA4Metric.product_views).label("product_views"),
                    func.sum(GA4Metric.add_to_carts).label("add_to_carts"),
                    func.sum(GA4Metric.checkouts).label("checkouts"),
                ).where(
                    GA4Metric.store_id == self.store_id,
                    GA4Metric.dimension_type == "overall",
                    GA4Metric.report_date >= start_date,
                    GA4Metric.report_date <= end_date,
                )
            ).one_or_none()
            if ga4_row and ga4_row.sessions is not None:
                sessions = int(ga4_row.sessions or 0)
                views = int(ga4_row.product_views or ga4_row.page_views or 0)
                atcs = int(ga4_row.add_to_carts or 0)
                checkouts = int(ga4_row.checkouts or 0)
                effective_source = "ga4"
                sessions_avail = sessions > 0
                views_avail = views > 0
                atcs_avail = atcs > 0
                checkouts_avail = checkouts > 0

        if data_source in EXTERNAL_BEHAVIOR_PROVIDERS or (
            data_source in (None, "auto")
            and effective_source == "pixel"
            and not sessions_avail
            and not views_avail
        ):
            ext_provider, ext_rows = self._external_rows(start_date, end_date, data_source)
            if ext_rows:
                sess_vals = [r.sessions for r in ext_rows if r.sessions is not None]
                pv_vals = [r.product_views for r in ext_rows if r.product_views is not None]
                pg_vals = [r.page_views for r in ext_rows if r.page_views is not None]
                atc_vals = [r.add_to_carts for r in ext_rows if r.add_to_carts is not None]
                chk_vals = [r.checkouts for r in ext_rows if r.checkouts is not None]
                sessions = sum(sess_vals) if sess_vals else 0
                views = sum(pv_vals) if pv_vals else (sum(pg_vals) if pg_vals else 0)
                atcs = sum(atc_vals) if atc_vals else 0
                checkouts = sum(chk_vals) if chk_vals else 0
                effective_source = ext_provider
                sessions_avail = bool(sess_vals)
                views_avail = bool(pv_vals or pg_vals)
                atcs_avail = bool(atc_vals)
                checkouts_avail = bool(chk_vals)

        if data_source == "shopify" or (
            effective_source == "pixel" and not sessions_avail and not views_avail and not atcs_avail
        ):
            if data_source == "shopify" or (not sessions_avail and not views_avail):
                sessions = 0
                views = 0
                atcs = 0
                checkouts = 0
                effective_source = "shopify"
                sessions_avail = False
                views_avail = False
                atcs_avail = False
                checkouts_avail = False

        # 2. Authoritative Shopify commerce orders & revenue
        order_rows = self.db.execute(
            select(
                Order.id,
                Order.order_date,
                Order.total_price,
                Order.currency,
            ).where(
                Order.store_id == self.store_id,
                Order.order_date >= start_dt,
                Order.order_date <= end_dt,
                Order.cancelled_at.is_(None),
                Order.is_test == False,
            )
        ).all()

        total_orders = len(order_rows)
        revenue = Decimal(str(round(sum((float(r.total_price or 0) for r in order_rows), 0.0), 2)))
        currency = order_rows[0].currency if order_rows and order_rows[0].currency else "USD"
        aov = Decimal(str(round(float(revenue) / total_orders, 2))) if total_orders > 0 else Decimal("0.00")

        denom = sessions if (sessions_avail and sessions > 0) else (views if (views_avail and views > 0) else 0)
        conversion_rate: Optional[Decimal] = (
            Decimal(str(round((total_orders / denom) * 100, 2))) if denom > 0 else None
        )
        atc_rate: Optional[Decimal] = (
            Decimal(str(round((atcs / views) * 100, 2)))
            if (views_avail and atcs_avail and views > 0)
            else None
        )
        chk_completion_rate: Optional[Decimal] = (
            Decimal(str(round((total_orders / checkouts) * 100, 2)))
            if (checkouts_avail and checkouts > 0)
            else None
        )

        # 3. Gross profit when COGS exists
        profit_rows = self.db.execute(
            select(OrderItem.quantity, OrderItem.price, Product.unit_cost)
            .join(Order, Order.id == OrderItem.order_id)
            .outerjoin(Product, Product.id == OrderItem.product_id)
            .where(
                Order.store_id == self.store_id,
                Order.order_date >= start_dt,
                Order.order_date <= end_dt,
                Order.cancelled_at.is_(None),
                Order.is_test == False,
            )
        ).all()
        items_with_cost = [r for r in profit_rows if r.unit_cost is not None]
        gross_profit: Optional[Decimal] = None
        if items_with_cost:
            gross_profit = Decimal(
                str(round(sum(((float(r.price) - float(r.unit_cost)) * r.quantity for r in items_with_cost), 0.0), 2))
            )

        return {
            "effective_source": effective_source,
            "currency": currency,
            "revenue": revenue,
            "total_orders": total_orders,
            "aov": aov,
            "sessions": sessions,
            "views": views,
            "add_to_carts": atcs,
            "checkouts": checkouts,
            "conversion_rate": conversion_rate,
            "add_to_cart_rate": atc_rate,
            "checkout_completion_rate": chk_completion_rate,
            "gross_profit": gross_profit,
            "sessions_avail": sessions_avail,
            "views_avail": views_avail,
            "atcs_avail": atcs_avail,
            "checkouts_avail": checkouts_avail,
            "order_rows": order_rows,
        }

    @staticmethod
    def _build_kpi_metric(
        current: Optional[Decimal],
        previous: Optional[Decimal],
        available: bool,
        source: str,
    ) -> KpiMetricValue:
        if not available or current is None:
            return KpiMetricValue(
                value=None,
                previous_value=previous,
                change_pct=None,
                available=False,
                source=source,
            )
        change_pct: Optional[Decimal] = None
        if previous is not None and previous != Decimal("0"):
            pct = ((float(current) - float(previous)) / abs(float(previous))) * 100
            change_pct = Decimal(str(round(pct, 1)))
        elif previous == Decimal("0") and current > Decimal("0"):
            change_pct = Decimal("100.0")
        elif previous == Decimal("0") and current == Decimal("0"):
            change_pct = Decimal("0.0")

        return KpiMetricValue(
            value=current,
            previous_value=previous,
            change_pct=change_pct,
            available=True,
            source=source,
        )

    def _compute_daily_trends(
        self,
        start_date: date,
        end_date: date,
        effective_source: str,
        order_rows: List[Any],
    ) -> List[DailyTrendPoint]:
        """Compute daily trend points strictly from database orders and behavioral records."""
        daily_orders: Dict[date, Dict[str, Any]] = {}
        for r in order_rows:
            d = r.order_date.date() if isinstance(r.order_date, datetime) else r.order_date
            if d not in daily_orders:
                daily_orders[d] = {"orders": 0, "revenue": Decimal("0.00")}
            daily_orders[d]["orders"] += 1
            daily_orders[d]["revenue"] += Decimal(str(round(float(r.total_price or 0), 2)))

        daily_behav: Dict[date, Dict[str, Optional[int]]] = {}
        start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)

        if effective_source == "pixel":
            ev_rows = self.db.execute(
                select(
                    StorefrontEvent.event_timestamp,
                    StorefrontEvent.event_type,
                    StorefrontEvent.session_id,
                ).where(
                    StorefrontEvent.store_id == self.store_id,
                    StorefrontEvent.event_timestamp >= start_dt,
                    StorefrontEvent.event_timestamp <= end_dt,
                )
            ).all()
            sess_by_day: Dict[date, set[str]] = {}
            for row in ev_rows:
                d = row.event_timestamp.date() if isinstance(row.event_timestamp, datetime) else row.event_timestamp
                if d not in daily_behav:
                    daily_behav[d] = {"sessions": 0, "views": 0, "atcs": 0}
                    sess_by_day[d] = set()
                if row.session_id:
                    sess_by_day[d].add(row.session_id)
                if row.event_type == "product_viewed":
                    daily_behav[d]["views"] = (daily_behav[d]["views"] or 0) + 1
                elif row.event_type == "product_added_to_cart":
                    daily_behav[d]["atcs"] = (daily_behav[d]["atcs"] or 0) + 1
            for d, sset in sess_by_day.items():
                daily_behav[d]["sessions"] = len(sset)
        elif effective_source == "ga4":
            ga4_rows = self.db.execute(
                select(GA4Metric).where(
                    GA4Metric.store_id == self.store_id,
                    GA4Metric.dimension_type == "overall",
                    GA4Metric.report_date >= start_date,
                    GA4Metric.report_date <= end_date,
                )
            ).scalars().all()
            for r in ga4_rows:
                d = r.report_date
                if d not in daily_behav:
                    daily_behav[d] = {"sessions": 0, "views": 0, "atcs": 0}
                daily_behav[d]["sessions"] = (daily_behav[d]["sessions"] or 0) + int(r.sessions or 0)
                daily_behav[d]["views"] = (daily_behav[d]["views"] or 0) + int(r.product_views or r.page_views or 0)
                daily_behav[d]["atcs"] = (daily_behav[d]["atcs"] or 0) + int(r.add_to_carts or 0)
        elif effective_source in EXTERNAL_BEHAVIOR_PROVIDERS:
            _, ext_rows = self._external_rows(start_date, end_date, effective_source)
            for r in ext_rows:
                d = r.report_date
                daily_behav[d] = {
                    "sessions": r.sessions,
                    "views": r.product_views if r.product_views is not None else r.page_views,
                    "atcs": r.add_to_carts,
                }

        points: List[DailyTrendPoint] = []
        cursor = start_date
        while cursor <= end_date:
            ord_info = daily_orders.get(cursor, {"orders": 0, "revenue": Decimal("0.00")})
            beh_info = daily_behav.get(cursor)
            sess_val = beh_info["sessions"] if beh_info else (0 if effective_source in ("pixel", "ga4") else None)
            view_val = beh_info["views"] if beh_info else (0 if effective_source in ("pixel", "ga4") else None)
            atc_val = beh_info["atcs"] if beh_info else (0 if effective_source in ("pixel", "ga4") else None)

            denom = sess_val if (sess_val is not None and sess_val > 0) else (view_val if (view_val is not None and view_val > 0) else 0)
            conv: Optional[Decimal] = (
                Decimal(str(round((ord_info["orders"] / denom) * 100, 2)))
                if denom > 0
                else (Decimal("0.00") if effective_source in ("pixel", "ga4") else None)
            )
            points.append(
                DailyTrendPoint(
                    date=cursor,
                    revenue=ord_info["revenue"],
                    orders=ord_info["orders"],
                    sessions=sess_val,
                    views=view_val,
                    add_to_carts=atc_val,
                    conversion_rate=conv,
                )
            )
            cursor += timedelta(days=1)
        return points

    def compute_dashboard_overview(
        self,
        start_date: date,
        end_date: date,
        data_source: Optional[str] = None,
    ) -> DashboardOverviewResponse:
        """Compute complete merchant-scoped Overview Dashboard response."""
        store = self.db.execute(
            select(ConnectedStore).where(ConnectedStore.id == self.store_id)
        ).scalar_one()
        merchant = self.db.execute(
            select(Merchant).where(Merchant.id == store.merchant_id)
        ).scalar_one()

        period_days = (end_date - start_date).days + 1
        prev_end = start_date - timedelta(days=1)
        prev_start = prev_end - timedelta(days=period_days - 1)

        curr = self._compute_period_snapshot(start_date, end_date, data_source=data_source)
        prev = self._compute_period_snapshot(prev_start, prev_end, data_source=data_source)
        eff_source = curr["effective_source"]

        kpis = DashboardKpiSet(
            revenue=self._build_kpi_metric(curr["revenue"], prev["revenue"], True, "shopify"),
            total_orders=self._build_kpi_metric(
                Decimal(curr["total_orders"]), Decimal(prev["total_orders"]), True, "shopify"
            ),
            aov=self._build_kpi_metric(curr["aov"], prev["aov"], True, "shopify"),
            conversion_rate=self._build_kpi_metric(
                curr["conversion_rate"],
                prev["conversion_rate"],
                curr["conversion_rate"] is not None,
                eff_source,
            ),
            sessions=self._build_kpi_metric(
                Decimal(curr["sessions"]) if curr["sessions_avail"] else None,
                Decimal(prev["sessions"]) if prev["sessions_avail"] else None,
                curr["sessions_avail"],
                eff_source,
            ),
            add_to_cart_rate=self._build_kpi_metric(
                curr["add_to_cart_rate"],
                prev["add_to_cart_rate"],
                curr["add_to_cart_rate"] is not None,
                eff_source,
            ),
            checkout_completion_rate=self._build_kpi_metric(
                curr["checkout_completion_rate"],
                prev["checkout_completion_rate"],
                curr["checkout_completion_rate"] is not None,
                eff_source,
            ),
            gross_profit=self._build_kpi_metric(
                curr["gross_profit"],
                prev["gross_profit"],
                curr["gross_profit"] is not None,
                "shopify",
            ),
        )

        trends = self._compute_daily_trends(start_date, end_date, eff_source, curr["order_rows"])

        # Funnel breakdown (4-stage breakdown + prepend Sessions stage)
        funnel_resp = self.compute_funnel_breakdown(
            start_date,
            end_date,
            data_source=eff_source if eff_source != "shopify" else "pixel",
        )
        sess_count = curr["sessions"] if curr["sessions_avail"] else 0
        views_count = curr["views"] if curr["views_avail"] else 0
        sess_to_view_rate = (
            Decimal(str(round((views_count / sess_count) * 100, 2)))
            if (curr["sessions_avail"] and curr["views_avail"] and sess_count > 0)
            else None
        )
        sessions_stage = FunnelStageMetric(
            stage="Sessions",
            count=sess_count,
            conversion_rate=Decimal("100.00") if curr["sessions_avail"] else None,
            dropoff_rate=Decimal(str(round(100.0 - float(sess_to_view_rate), 2)))
            if sess_to_view_rate is not None
            else None,
            data_source=eff_source,
            available=curr["sessions_avail"],
        )
        # Ensure Purchases Completed reflects authoritative Shopify orders when behavioral purchase is unavailable
        base_stages = list(funnel_resp.stages)
        if base_stages and eff_source == "shopify":
            for st in base_stages:
                if st.stage != "Purchases Completed":
                    st.available = False
                    st.conversion_rate = None
                    st.dropoff_rate = None
                    st.data_source = "shopify"
                else:
                    st.count = curr["total_orders"]
                    st.data_source = "shopify"
                    st.available = True
        dashboard_funnel = [sessions_stage] + base_stages

        missing_metrics = []
        if not curr["sessions_avail"]:
            missing_metrics.append("sessions")
        if not curr["views_avail"]:
            missing_metrics.append("product_views")
        if not curr["atcs_avail"]:
            missing_metrics.append("add_to_carts")
        if not curr["checkouts_avail"]:
            missing_metrics.append("checkouts")

        data_coverage = DataCoverage(
            analytics_source=eff_source,
            commerce_source="shopify",
            available_sources=self._get_available_sources(start_date, end_date),
            sessions_available=curr["sessions_avail"],
            product_views_available=curr["views_avail"],
            add_to_carts_available=curr["atcs_avail"],
            checkouts_available=curr["checkouts_avail"],
            missing_metrics=missing_metrics,
        )

        # Active leaks & severity breakdown
        active_leaks_rows = self.db.execute(
            select(DetectedLeak, Product)
            .outerjoin(Product, Product.id == DetectedLeak.product_id)
            .where(
                DetectedLeak.store_id == self.store_id,
                DetectedLeak.status.in_(["new", "reviewed"]),
            )
            .order_by(DetectedLeak.detected_at.desc())
        ).all()

        sev_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        leaks_by_product: set[uuid.UUID] = set()
        sev_rank = {"critical": 4, "high": 3, "medium": 2, "low": 1}
        best_leak_tuple = None
        for lk, pr in active_leaks_rows:
            s_key = (lk.severity or "low").lower()
            if s_key in sev_counts:
                sev_counts[s_key] += 1
            if lk.product_id:
                leaks_by_product.add(lk.product_id)
            rank_key = (sev_rank.get(s_key, 0), float(lk.confidence_score or 0), lk.sample_size)
            if best_leak_tuple is None or rank_key > best_leak_tuple[0]:
                best_leak_tuple = (rank_key, lk, pr)

        highest_leak_resp = None
        if best_leak_tuple is not None:
            _, top_lk, top_pr = best_leak_tuple
            highest_leak_resp = DetectedLeakResponse(
                id=top_lk.id,
                store_id=top_lk.store_id,
                product_id=top_lk.product_id,
                product_title=top_pr.title if top_pr else "Store Overall",
                product_handle=top_pr.handle if top_pr else None,
                product_price=top_pr.price if top_pr else None,
                product_cost=top_pr.unit_cost if top_pr else None,
                leak_type=top_lk.leak_type,
                metric_affected=top_lk.metric_affected,
                observed_value=top_lk.observed_value,
                baseline_value=top_lk.baseline_value,
                sample_size=top_lk.sample_size,
                period_start=top_lk.period_start,
                period_end=top_lk.period_end,
                severity=top_lk.severity,
                confidence_score=top_lk.confidence_score,
                evidence_quality=top_lk.evidence_quality,
                reason=top_lk.reason,
                status=top_lk.status,
                detected_at=top_lk.detected_at,
            )

        leak_summary = DashboardLeakSummary(
            total_leaks=len(active_leaks_rows),
            severity_breakdown=DashboardLeakSeverityBreakdown(**sev_counts),
            highest_priority_leak=highest_leak_resp,
        )

        # Product intelligence (Shopify catalog + orders + COGS + inventory + pixel/PostHog product views)
        prod_rows = self.compute_product_metrics_table(start_date, end_date)
        product_intel: List[DashboardProductIntelligence] = []
        for row in prod_rows:
            p: Product = row["product"]
            inv_qty = sum(int(v.inventory_quantity or 0) for v in (p.variants or []))
            p_views = int(row["views"])
            p_atcs = int(row["add_to_carts"])
            p_atc_rate = row["add_to_cart_rate"]
            p_views_avail = eff_source == "pixel" and curr["views_avail"]
            p_views_source: Optional[str] = "pixel" if p_views_avail else None

            if not p_views_avail and row["views_source"]:
                p_views_avail = True
                p_views_source = row["views_source"]

            p_conv_rate: Optional[Decimal] = (
                Decimal(str(round((row["purchases"] / p_views) * 100, 2)))
                if (p_views_avail and p_views > 0)
                else None
            )

            if p.id in leaks_by_product:
                perf_status = "leak_detected"
            elif inv_qty <= 0:
                perf_status = "out_of_stock"
            elif inv_qty <= 5:
                perf_status = "low_stock"
            elif not p_views_avail or p_views < 50:
                perf_status = "insufficient_data"
            else:
                perf_status = "healthy"

            product_intel.append(
                DashboardProductIntelligence(
                    id=p.id,
                    title=p.title,
                    handle=p.handle,
                    product_type=p.product_type,
                    vendor=p.vendor,
                    price=p.price,
                    unit_cost=p.unit_cost,
                    views=p_views if p_views_avail else None,
                    add_to_carts=p_atcs if p_views_avail else None,
                    add_to_cart_rate=p_atc_rate if p_views_avail else None,
                    purchases=int(row["purchases"]),
                    conversion_rate=p_conv_rate,
                    revenue=row["revenue"],
                    gross_margin_pct=row["gross_margin_pct"],
                    inventory_quantity=inv_qty,
                    performance_status=perf_status,
                    views_available=p_views_avail,
                    views_source=p_views_source,
                )
            )
        product_intel.sort(key=lambda x: (float(x.revenue), x.views or 0), reverse=True)

        # Top AI Recommendations
        rec_rows = self.db.execute(
            select(Recommendation, Product)
            .outerjoin(Product, Product.id == Recommendation.product_id)
            .where(Recommendation.store_id == self.store_id)
            .order_by(Recommendation.priority_score.desc().nullslast(), Recommendation.created_at.desc())
            .limit(5)
        ).all()
        top_recs = [
            DashboardRecommendationSummary(
                id=rec.id,
                title=rec.title,
                priority=rec.priority,
                priority_score=rec.priority_score,
                target_stage=rec.target_stage,
                detected_problem=rec.detected_problem,
                suggested_action=rec.suggested_action,
                supporting_evidence=rec.supporting_evidence if isinstance(rec.supporting_evidence, dict) else {},
                potential_impact_estimate=rec.potential_impact_estimate,
                status=rec.status,
                product_title=pr.title if pr else None,
            )
            for rec, pr in rec_rows
        ]

        # Integration health summary
        conns = self.db.execute(
            select(DataSourceConnection).where(DataSourceConnection.store_id == self.store_id)
        ).scalars().all()
        conn_map = {c.provider: c for c in conns}
        avail_sources = set(data_coverage.available_sources)
        is_demo_store = bool(merchant.is_demo or store.data_source == "demo")

        shopify_connected = bool(store.is_active and (store.access_token_encrypted is not None or is_demo_store))
        ga4_conn = conn_map.get("ga4")
        ph_conn = conn_map.get("posthog")
        mp_conn = conn_map.get("mixpanel")

        integrations = [
            IntegrationHealthItem(
                provider="shopify",
                display_name="Shopify Commerce",
                role="commerce",
                is_connected=shopify_connected,
                status=store.sync_status if shopify_connected else "not_connected",
                target_label=store.shop_domain if shopify_connected else None,
                last_sync_at=store.last_sync_at,
                last_sync_error=store.last_sync_error,
                data_available=("shopify" in avail_sources) or len(prod_rows) > 0,
            ),
            IntegrationHealthItem(
                provider="ga4",
                display_name="Google Analytics 4",
                role="analytics",
                is_connected=bool(ga4_conn and ga4_conn.connection_status == "connected"),
                status=ga4_conn.connection_status if ga4_conn else "disconnected",
                target_label=ga4_conn.provider_property_name if ga4_conn else None,
                last_sync_at=ga4_conn.last_sync_at if ga4_conn else None,
                last_sync_error=ga4_conn.last_sync_error if ga4_conn else None,
                data_available="ga4" in avail_sources,
            ),
            IntegrationHealthItem(
                provider="posthog",
                display_name="PostHog Analytics",
                role="analytics",
                is_connected=bool(ph_conn and ph_conn.connection_status == "connected"),
                status=ph_conn.connection_status if ph_conn else "disconnected",
                target_label=ph_conn.provider_property_name if ph_conn else None,
                last_sync_at=ph_conn.last_sync_at if ph_conn else None,
                last_sync_error=ph_conn.last_sync_error if ph_conn else None,
                data_available="posthog" in avail_sources,
            ),
            IntegrationHealthItem(
                provider="mixpanel",
                display_name="Mixpanel Analytics",
                role="analytics",
                is_connected=bool(mp_conn and mp_conn.connection_status == "connected"),
                status=mp_conn.connection_status if mp_conn else "disconnected",
                target_label=mp_conn.provider_property_name if mp_conn else None,
                last_sync_at=mp_conn.last_sync_at if mp_conn else None,
                last_sync_error=mp_conn.last_sync_error if mp_conn else None,
                data_available="mixpanel" in avail_sources,
            ),
        ]

        return DashboardOverviewResponse(
            store_id=self.store_id,
            shop_domain=store.shop_domain if shopify_connected else "",
            is_demo=is_demo_store,
            currency=curr["currency"],
            period_start=start_date,
            period_end=end_date,
            previous_period_start=prev_start,
            previous_period_end=prev_end,
            data_source=eff_source,
            kpis=kpis,
            trends=trends,
            funnel_stages=dashboard_funnel,
            device_breakdown=funnel_resp.device_breakdown,
            source_breakdown=funnel_resp.source_breakdown,
            data_coverage=data_coverage,
            products=product_intel[:12],
            leak_summary=leak_summary,
            top_recommendations=top_recs,
            integrations=integrations,
        )

    def compute_ads_analytics(
        self,
        start_date: date,
        end_date: date,
        provider_filter: Optional[str] = None,
    ) -> AdsAnalyticsResponse:
        """Compute cross-platform Google Ads + Meta Ads analytics without mixing with Shopify orders."""
        commerce = self._compute_period_snapshot(start_date, end_date, data_source="shopify")
        shopify_currency = commerce["currency"]
        shopify_revenue = commerce["revenue"]
        shopify_gross_profit = commerce["gross_profit"]

        stmt = select(AdPerformanceMetric).where(
            AdPerformanceMetric.store_id == self.store_id,
            AdPerformanceMetric.report_date >= start_date,
            AdPerformanceMetric.report_date <= end_date,
            AdPerformanceMetric.ad_id == "",
        )
        if provider_filter in ("google_ads", "meta_ads"):
            stmt = stmt.where(AdPerformanceMetric.provider == provider_filter)

        rows = self.db.execute(stmt).scalars().all()

        def _summarize_platform(prov: str, display: str) -> AdPlatformSummary:
            p_rows = [r for r in rows if r.provider == prov]
            if not p_rows:
                return AdPlatformSummary(provider=prov, display_name=display, available=False)
            currencies = {r.currency for r in p_rows if r.currency}
            curr = next(iter(currencies)) if len(currencies) == 1 else "MIXED"
            spend_val = (
                Decimal(str(round(sum(float(r.spend) for r in p_rows), 2)))
                if len(currencies) <= 1 and all(r.spend is not None for r in p_rows)
                else None
            )
            impr = (
                sum(int(r.impressions) for r in p_rows)
                if all(r.impressions is not None for r in p_rows)
                else None
            )
            clks = (
                sum(int(r.clicks) for r in p_rows)
                if all(r.clicks is not None for r in p_rows)
                else None
            )
            ctr = (
                Decimal(str(round((clks / impr) * 100, 4)))
                if impr is not None and impr > 0 and clks is not None
                else None
            )
            cpc = (
                Decimal(str(round(float(spend_val) / clks, 4)))
                if clks is not None and clks > 0 and spend_val is not None
                else None
            )

            windows = {r.attribution_window for r in p_rows if r.attribution_window}
            attribution_aligned = len(windows) == 1 and all(
                r.attribution_window is not None for r in p_rows
            )
            attr_conv = (
                Decimal(str(round(sum(float(r.attributed_conversions) for r in p_rows), 4)))
                if all(r.attributed_conversions is not None for r in p_rows)
                and attribution_aligned
                else None
            )
            attr_val = (
                Decimal(str(round(sum(float(r.attributed_conversion_value) for r in p_rows), 2)))
                if all(r.attributed_conversion_value is not None for r in p_rows)
                and len(currencies) <= 1
                and attribution_aligned
                else None
            )
            roas = (
                Decimal(str(round(float(attr_val) / float(spend_val), 2)))
                if (attr_val is not None and spend_val is not None and spend_val > 0)
                else None
            )
            return AdPlatformSummary(
                provider=prov,
                display_name=display,
                spend=spend_val,
                currency=curr,
                impressions=impr,
                clicks=clks,
                ctr=ctr,
                cpc=cpc,
                attributed_conversions=attr_conv,
                attributed_conversion_value=attr_val,
                platform_roas=roas,
                attribution_window=next(iter(windows)) if len(windows) == 1 else None,
                campaigns_count=len({(r.ad_account_id, r.campaign_id) for r in p_rows}),
                available=True,
            )

        google_summary = _summarize_platform("google_ads", "Google Ads")
        meta_summary = _summarize_platform("meta_ads", "Meta Ads")

        all_currencies = {r.currency for r in rows if r.currency}
        currencies_aligned = len(all_currencies) <= 1 and (
            not all_currencies or next(iter(all_currencies)) == shopify_currency
        )
        currency_note = None
        if not currencies_aligned:
            currency_note = (
                f"Currency mismatch detected (Shopify: {shopify_currency}, Ads: {', '.join(sorted(all_currencies))}). "
                "Combined spend, MER, and contribution profit are withheld to prevent invalid cross-currency sums."
            )

        total_impressions = (
            sum(int(r.impressions) for r in rows)
            if rows and all(r.impressions is not None for r in rows)
            else None
        )
        total_clicks = (
            sum(int(r.clicks) for r in rows)
            if rows and all(r.clicks is not None for r in rows)
            else None
        )
        blended_ctr = (
            Decimal(str(round((total_clicks / total_impressions) * 100, 4)))
            if total_impressions is not None
            and total_impressions > 0
            and total_clicks is not None
            else None
        )

        total_ad_spend: Optional[Decimal] = None
        blended_cpc: Optional[Decimal] = None
        store_mer: Optional[Decimal] = None
        contribution_profit: Optional[Decimal] = None

        if currencies_aligned and rows and all(r.spend is not None for r in rows):
            total_ad_spend = Decimal(str(round(sum(float(r.spend) for r in rows), 2)))
            if total_clicks is not None and total_clicks > 0:
                blended_cpc = Decimal(str(round(float(total_ad_spend) / total_clicks, 4)))
            if total_ad_spend > 0:
                store_mer = Decimal(str(round(float(shopify_revenue) / float(total_ad_spend), 2)))
            if shopify_gross_profit is not None:
                contribution_profit = Decimal(
                    str(round(float(shopify_gross_profit) - float(total_ad_spend), 2))
                )

        # Campaign aggregation
        camp_map: Dict[tuple, Dict[str, Any]] = {}
        for r in rows:
            key = (r.provider, r.ad_account_id, r.campaign_id)
            if key not in camp_map:
                camp_map[key] = {
                    "provider": r.provider,
                    "ad_account_id": r.ad_account_id,
                    "campaign_id": r.campaign_id,
                    "campaign_name": r.campaign_name,
                    "currency": r.currency,
                    "currencies": set(),
                    "attribution_window": r.attribution_window,
                    "impressions": 0,
                    "has_impr": False,
                    "missing_impr": False,
                    "reach": 0,
                    "has_reach": False,
                    "clicks": 0,
                    "has_clicks": False,
                    "missing_clicks": False,
                    "link_clicks": 0,
                    "has_link_clicks": False,
                    "spend": Decimal("0.00"),
                    "missing_spend": False,
                    "conv": Decimal("0"),
                    "has_conv": False,
                    "missing_conv": False,
                    "conv_val": Decimal("0.00"),
                    "has_conv_val": False,
                    "missing_conv_val": False,
                    "attribution_windows": set(),
                    "missing_attribution_window": False,
                }
            b = camp_map[key]
            if r.attribution_window:
                b["attribution_windows"].add(r.attribution_window)
            else:
                b["missing_attribution_window"] = True
            if r.currency:
                b["currencies"].add(r.currency)
            if r.spend is not None:
                b["spend"] += Decimal(str(r.spend))
            else:
                b["missing_spend"] = True
            if r.impressions is not None:
                b["impressions"] += r.impressions
                b["has_impr"] = True
            else:
                b["missing_impr"] = True
            if r.reach is not None:
                b["reach"] += r.reach
                b["has_reach"] = True
            if r.clicks is not None:
                b["clicks"] += r.clicks
                b["has_clicks"] = True
            else:
                b["missing_clicks"] = True
            if r.link_clicks is not None:
                b["link_clicks"] += r.link_clicks
                b["has_link_clicks"] = True
            if r.attributed_conversions is not None:
                b["conv"] += Decimal(str(r.attributed_conversions))
                b["has_conv"] = True
            else:
                b["missing_conv"] = True
            if r.attributed_conversion_value is not None:
                b["conv_val"] += Decimal(str(r.attributed_conversion_value))
                b["has_conv_val"] = True
            else:
                b["missing_conv_val"] = True

        campaigns: List[AdCampaignPerformance] = []
        for b in camp_map.values():
            currency_aligned = len(b["currencies"]) <= 1
            c_spend = (
                Decimal(str(round(float(b["spend"]), 2)))
                if currency_aligned and not b["missing_spend"]
                else None
            )
            attribution_aligned = (
                len(b["attribution_windows"]) == 1
                and not b["missing_attribution_window"]
            )
            c_impr = (
                b["impressions"]
                if b["has_impr"] and not b["missing_impr"]
                else None
            )
            c_clks = b["clicks"] if b["has_clicks"] and not b["missing_clicks"] else None
            c_ctr = Decimal(str(round((c_clks / c_impr) * 100, 4))) if (c_impr and c_impr > 0 and c_clks is not None) else None
            c_cpc = (
                Decimal(str(round(float(c_spend) / c_clks, 4)))
                if c_clks and c_clks > 0 and c_spend is not None
                else None
            )
            c_val = (
                Decimal(str(round(float(b["conv_val"]), 2)))
                if b["has_conv_val"]
                and not b["missing_conv_val"]
                and currency_aligned
                and attribution_aligned
                else None
            )
            c_roas = (
                Decimal(str(round(float(c_val) / float(c_spend), 2)))
                if (c_val is not None and c_spend is not None and c_spend > 0)
                else None
            )
            campaigns.append(
                AdCampaignPerformance(
                    provider=b["provider"],
                    ad_account_id=b["ad_account_id"],
                    campaign_id=b["campaign_id"],
                    campaign_name=b["campaign_name"],
                    currency=b["currency"] if currency_aligned else "MIXED",
                    impressions=c_impr,
                    reach=b["reach"] if b["has_reach"] else None,
                    clicks=c_clks,
                    link_clicks=b["link_clicks"] if b["has_link_clicks"] else None,
                    spend=c_spend,
                    ctr=c_ctr,
                    cpc=c_cpc,
                    attributed_conversions=(
                        Decimal(str(round(float(b["conv"]), 4)))
                        if b["has_conv"] and not b["missing_conv"] and attribution_aligned
                        else None
                    ),
                    attributed_conversion_value=c_val,
                    platform_roas=c_roas,
                    attribution_window=(
                        next(iter(b["attribution_windows"]))
                        if len(b["attribution_windows"]) == 1
                        else None
                    ),
                )
            )
        campaigns.sort(key=lambda x: float(x.spend or 0), reverse=True)

        # Daily trends
        provider_currency_aligned = {
            prov: len({r.currency for r in rows if r.provider == prov and r.currency}) <= 1
            for prov in ("google_ads", "meta_ads")
        }
        provider_has_data = {
            prov: any(r.provider == prov for r in rows)
            for prov in ("google_ads", "meta_ads")
        }
        by_day: Dict[date, Dict[str, Any]] = {}
        for r in rows:
            d = r.report_date
            if d not in by_day:
                by_day[d] = {
                    "g_spend": Decimal("0.00"),
                    "m_spend": Decimal("0.00"),
                    "impr": 0,
                    "clks": 0,
                    "has_impr": False,
                    "has_clks": False,
                    "missing_impr": False,
                    "missing_clks": False,
                    "g_spend_missing": False,
                    "m_spend_missing": False,
                }
            if r.provider == "google_ads":
                if r.spend is not None:
                    by_day[d]["g_spend"] += Decimal(str(r.spend))
                else:
                    by_day[d]["g_spend_missing"] = True
            elif r.provider == "meta_ads":
                if r.spend is not None:
                    by_day[d]["m_spend"] += Decimal(str(r.spend))
                else:
                    by_day[d]["m_spend_missing"] = True
            if r.impressions is not None:
                by_day[d]["impr"] += r.impressions
                by_day[d]["has_impr"] = True
            else:
                by_day[d]["missing_impr"] = True
            if r.clicks is not None:
                by_day[d]["clks"] += r.clicks
                by_day[d]["has_clks"] = True
            else:
                by_day[d]["missing_clks"] = True

        daily_trends: List[AdDailyTrendPoint] = []
        cursor = start_date
        while cursor <= end_date:
            info = by_day.get(
                cursor,
                {
                    "g_spend": Decimal("0.00"),
                    "m_spend": Decimal("0.00"),
                    "impr": 0,
                    "clks": 0,
                    "has_impr": False,
                    "has_clks": False,
                    "missing_impr": False,
                    "missing_clks": False,
                    "g_spend_missing": False,
                    "m_spend_missing": False,
                },
            )
            g_sp = Decimal(str(round(float(info["g_spend"]), 2)))
            m_sp = Decimal(str(round(float(info["m_spend"]), 2)))
            g_spend = (
                g_sp
                if provider_currency_aligned["google_ads"]
                and provider_has_data["google_ads"]
                and not info["g_spend_missing"]
                else None
            )
            m_spend = (
                m_sp
                if provider_currency_aligned["meta_ads"]
                and provider_has_data["meta_ads"]
                and not info["m_spend_missing"]
                else None
            )
            daily_spend_components: List[Decimal] = []
            daily_spend_complete = True
            for provider_present, spend in (
                (provider_has_data["google_ads"], g_spend),
                (provider_has_data["meta_ads"], m_spend),
            ):
                if provider_present:
                    if spend is None:
                        daily_spend_complete = False
                    else:
                        daily_spend_components.append(spend)
            daily_trends.append(
                AdDailyTrendPoint(
                    date=cursor,
                    google_ads_spend=g_spend,
                    meta_ads_spend=m_spend,
                    total_spend=(
                        sum(daily_spend_components, start=Decimal("0.00"))
                        if currencies_aligned
                        and daily_spend_components
                        and daily_spend_complete
                        else None
                    ),
                    impressions=(
                        info["impr"]
                        if info["has_impr"] and not info["missing_impr"]
                        else None
                    ),
                    clicks=(
                        info["clks"]
                        if info["has_clks"] and not info["missing_clks"]
                        else None
                    ),
                )
            )
            cursor += timedelta(days=1)

        return AdsAnalyticsResponse(
            period_start=start_date,
            period_end=end_date,
            shopify_currency=shopify_currency,
            currencies_aligned=currencies_aligned,
            currency_note=currency_note,
            total_ad_spend=total_ad_spend,
            total_impressions=total_impressions,
            total_clicks=total_clicks,
            blended_ctr=blended_ctr,
            blended_cpc=blended_cpc,
            shopify_revenue=shopify_revenue,
            shopify_gross_profit=shopify_gross_profit,
            store_mer=store_mer,
            contribution_profit_after_ad_spend=contribution_profit,
            google_ads=google_summary,
            meta_ads=meta_summary,
            campaigns=campaigns,
            daily_trends=daily_trends,
        )
