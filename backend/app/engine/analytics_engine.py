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
from app.schemas.analytics import (
    AnalyticsOverviewResponse,
    DataCoverage,
    FunnelAnalyticsResponse,
    FunnelStageMetric,
    SegmentBreakdown,
)


class AnalyticsEngine:
    """Calculates e-commerce conversion funnels, financial efficiency, and segmentations."""

    def __init__(self, db: Session, store_id: uuid.UUID):
        self.db = db
        self.store_id = store_id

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
        if data_source == "posthog" or (
            data_source in (None, "auto")
            and effective_source == "pixel"
            and total_views == 0
            and total_sessions == 0
        ):
            ext_rows = self.db.execute(
                select(ExternalAnalyticsMetric).where(
                    ExternalAnalyticsMetric.store_id == self.store_id,
                    ExternalAnalyticsMetric.provider == "posthog",
                    ExternalAnalyticsMetric.dimension_type == "overall",
                    ExternalAnalyticsMetric.report_date >= start_date,
                    ExternalAnalyticsMetric.report_date <= end_date,
                )
            ).scalars().all()
            if ext_rows:
                sess_vals = [r.sessions for r in ext_rows if r.sessions is not None]
                pv_vals = [r.product_views for r in ext_rows if r.product_views is not None]
                pg_vals = [r.page_views for r in ext_rows if r.page_views is not None]
                atc_vals = [r.add_to_carts for r in ext_rows if r.add_to_carts is not None]
                chk_vals = [r.checkouts for r in ext_rows if r.checkouts is not None]

                total_sessions = sum(sess_vals) if sess_vals else 0
                total_views = sum(pv_vals) if pv_vals else (sum(pg_vals) if pg_vals else 0)
                total_atcs = sum(atc_vals) if atc_vals else 0
                effective_source = "posthog"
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
        if data_source == "posthog" or (not raw_events and data_source in (None, "auto")):
            ext_records = self.db.execute(
                select(ExternalAnalyticsMetric).where(
                    ExternalAnalyticsMetric.store_id == self.store_id,
                    ExternalAnalyticsMetric.provider == "posthog",
                    ExternalAnalyticsMetric.report_date >= start_date,
                    ExternalAnalyticsMetric.report_date <= end_date,
                )
            ).scalars().all()
            if ext_records:
                return self._compute_external_funnel("posthog", start_date, end_date, ext_records)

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

        results = []
        for p in prods:
            v = counts.get((p.shopify_product_id, "product_viewed"), 0)
            a = counts.get((p.shopify_product_id, "product_added_to_cart"), 0)
            c = counts.get((p.shopify_product_id, "checkout_started"), 0)
            pur = counts.get((p.shopify_product_id, "checkout_completed"), 0)

            units_sold, prod_rev = sales.get(p.id, (0, Decimal("0.00")))
            if units_sold == 0 and pur > 0:
                units_sold = pur
                prod_rev = Decimal(str(round(pur * float(p.price or 0), 2)))

            atc_rate = Decimal(str(round((a / v * 100), 2))) if v > 0 else None
            chk_rate = Decimal(str(round((c / a * 100), 2))) if a > 0 else None
            pur_rate = Decimal(str(round((pur / c * 100), 2))) if c > 0 else None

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
            })

        return results
