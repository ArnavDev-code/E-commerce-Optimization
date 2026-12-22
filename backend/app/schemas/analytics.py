"""Analytics and product Pydantic schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, List, Optional
from pydantic import BaseModel, ConfigDict, Field


# ── Product Schemas ───────────────────────────────────────────────────────────

class VariantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    shopify_variant_id: Optional[str] = None
    sku: Optional[str] = None
    title: Optional[str] = None
    price: Optional[Decimal] = None
    unit_cost: Optional[Decimal] = None
    inventory_quantity: int
    available: bool


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    shopify_product_id: Optional[str] = None
    title: str
    handle: Optional[str] = None
    product_type: Optional[str] = None
    vendor: Optional[str] = None
    status: str
    price: Optional[Decimal] = None
    compare_at_price: Optional[Decimal] = None
    unit_cost: Optional[Decimal] = None
    cost_source: Optional[str] = None
    image_url: Optional[str] = None
    created_at: datetime
    synced_at: Optional[datetime] = None
    variants: List[VariantResponse] = []

    # Dynamically aggregated metrics
    views: int = 0
    add_to_carts: int = 0
    add_to_cart_rate: Optional[Decimal] = None
    atc_rate: Optional[Decimal] = None
    checkout_rate: Optional[Decimal] = None
    purchase_rate: Optional[Decimal] = None
    purchases: int = 0
    revenue: Decimal = Decimal("0.00")
    gross_margin_pct: Optional[Decimal] = None
    inventory_quantity: int = 0


class ProductCostUpdate(BaseModel):
    """Payload for updating product unit cost (COGS)."""
    unit_cost: Decimal = Field(gt=0, description="Cost of goods sold per unit")
    cost_source: str = Field(default="manual", description="shopify|manual|upload")


class BulkCostItem(BaseModel):
    sku: Optional[str] = None
    handle: Optional[str] = None
    product_id: Optional[uuid.UUID] = None
    unit_cost: Decimal = Field(gt=0)


class BulkCostUploadRequest(BaseModel):
    items: List[BulkCostItem]


# ── Analytics Schemas ─────────────────────────────────────────────────────────

class DataCoverage(BaseModel):
    """Explicit source attribution and metric availability metadata."""
    analytics_source: str = "pixel"
    commerce_source: str = "shopify"
    available_sources: List[str] = []
    sessions_available: bool = False
    product_views_available: bool = False
    add_to_carts_available: bool = False
    checkouts_available: bool = False
    missing_metrics: List[str] = []


class FunnelStageMetric(BaseModel):
    stage: str
    count: int
    conversion_rate: Optional[Decimal] = None  # Progression rate from prior stage
    dropoff_rate: Optional[Decimal] = None
    data_source: str = "pixel"
    available: bool = True


class SegmentBreakdown(BaseModel):
    segment_value: str
    views: int
    add_to_carts: int
    add_to_cart_rate: Optional[Decimal] = None
    purchases: int
    conversion_rate: Optional[Decimal] = None
    revenue: Decimal


class FunnelAnalyticsResponse(BaseModel):
    period_start: date
    period_end: date
    data_source: str = "pixel"
    stages: List[FunnelStageMetric]
    device_breakdown: List[SegmentBreakdown]
    source_breakdown: List[SegmentBreakdown]
    data_coverage: Optional[DataCoverage] = None


class AnalyticsOverviewResponse(BaseModel):
    period_start: date
    period_end: date
    total_sessions: int
    total_views: int
    total_add_to_carts: int
    total_orders: int
    revenue: Decimal
    aov: Decimal
    overall_conversion_rate: Decimal
    gross_profit: Optional[Decimal] = None
    gross_profit_per_visitor: Optional[Decimal] = None
    detected_leaks_count: int
    data_source: str = "pixel"
    data_coverage: Optional[DataCoverage] = None


# ── Leak Schemas ──────────────────────────────────────────────────────────────

class DetectedLeakResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    product_id: Optional[uuid.UUID] = None
    product_title: Optional[str] = None
    product_handle: Optional[str] = None
    product_price: Optional[Decimal] = None
    product_cost: Optional[Decimal] = None
    leak_type: str
    metric_affected: str
    observed_value: Decimal
    baseline_value: Decimal
    sample_size: int
    period_start: date
    period_end: date
    severity: str
    confidence_score: Optional[Decimal] = None
    evidence_quality: str
    reason: str
    status: str
    detected_at: datetime


class LeakDetectRequest(BaseModel):
    days: int = Field(default=30, ge=7, le=90)
    min_sample_size: int = Field(default=50, ge=10)


# ── Dashboard Overview Schemas ────────────────────────────────────────────────

class KpiMetricValue(BaseModel):
    value: Optional[Decimal] = None
    previous_value: Optional[Decimal] = None
    change_pct: Optional[Decimal] = None
    available: bool = True
    source: str = "shopify"


class DashboardKpiSet(BaseModel):
    revenue: KpiMetricValue
    total_orders: KpiMetricValue
    aov: KpiMetricValue
    conversion_rate: KpiMetricValue
    sessions: KpiMetricValue
    add_to_cart_rate: KpiMetricValue
    checkout_completion_rate: KpiMetricValue
    gross_profit: KpiMetricValue


class DailyTrendPoint(BaseModel):
    date: date
    revenue: Decimal = Decimal("0.00")
    orders: int = 0
    sessions: Optional[int] = None
    views: Optional[int] = None
    add_to_carts: Optional[int] = None
    conversion_rate: Optional[Decimal] = None


class DashboardProductIntelligence(BaseModel):
    id: uuid.UUID
    title: str
    handle: Optional[str] = None
    product_type: Optional[str] = None
    vendor: Optional[str] = None
    price: Optional[Decimal] = None
    unit_cost: Optional[Decimal] = None
    views: Optional[int] = None
    add_to_carts: Optional[int] = None
    add_to_cart_rate: Optional[Decimal] = None
    purchases: int = 0
    conversion_rate: Optional[Decimal] = None
    revenue: Decimal = Decimal("0.00")
    gross_margin_pct: Optional[Decimal] = None
    inventory_quantity: int = 0
    performance_status: str = "healthy"
    views_available: bool = False
    views_source: Optional[str] = None


class DashboardLeakSeverityBreakdown(BaseModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0


class DashboardLeakSummary(BaseModel):
    total_leaks: int = 0
    severity_breakdown: DashboardLeakSeverityBreakdown
    highest_priority_leak: Optional[DetectedLeakResponse] = None


class DashboardRecommendationSummary(BaseModel):
    id: uuid.UUID
    title: str
    priority: str
    priority_score: Optional[Decimal] = None
    target_stage: str
    detected_problem: str
    suggested_action: str
    supporting_evidence: dict = Field(default_factory=dict)
    potential_impact_estimate: Optional[Decimal] = None
    status: str
    product_title: Optional[str] = None


class IntegrationHealthItem(BaseModel):
    provider: str
    display_name: str
    role: str
    is_connected: bool
    status: str
    target_label: Optional[str] = None
    last_sync_at: Optional[datetime] = None
    last_sync_error: Optional[str] = None
    data_available: bool = False


class DashboardOverviewResponse(BaseModel):
    store_id: uuid.UUID
    shop_domain: str
    is_demo: bool
    currency: str = "USD"
    period_start: date
    period_end: date
    previous_period_start: date
    previous_period_end: date
    data_source: str
    kpis: DashboardKpiSet
    trends: List[DailyTrendPoint]
    funnel_stages: List[FunnelStageMetric]
    device_breakdown: List[SegmentBreakdown]
    source_breakdown: List[SegmentBreakdown]
    data_coverage: DataCoverage
    products: List[DashboardProductIntelligence]
    leak_summary: DashboardLeakSummary
    top_recommendations: List[DashboardRecommendationSummary]
    integrations: List[IntegrationHealthItem]


# ── Advertising Analytics Schemas ─────────────────────────────────────────────

class AdPlatformSummary(BaseModel):
    provider: str
    display_name: str
    spend: Optional[Decimal] = None
    currency: str = "USD"
    impressions: Optional[int] = None
    clicks: Optional[int] = None
    ctr: Optional[Decimal] = None
    cpc: Optional[Decimal] = None
    attributed_conversions: Optional[Decimal] = None
    attributed_conversion_value: Optional[Decimal] = None
    platform_roas: Optional[Decimal] = None
    attribution_window: Optional[str] = None
    campaigns_count: int = 0
    available: bool = False


class AdCampaignPerformance(BaseModel):
    provider: str
    ad_account_id: str
    campaign_id: str
    campaign_name: str
    currency: str = "USD"
    impressions: Optional[int] = None
    reach: Optional[int] = None
    clicks: Optional[int] = None
    link_clicks: Optional[int] = None
    spend: Optional[Decimal] = None
    ctr: Optional[Decimal] = None
    cpc: Optional[Decimal] = None
    attributed_conversions: Optional[Decimal] = None
    attributed_conversion_value: Optional[Decimal] = None
    platform_roas: Optional[Decimal] = None
    attribution_window: Optional[str] = None


class AdDailyTrendPoint(BaseModel):
    date: date
    google_ads_spend: Optional[Decimal] = None
    meta_ads_spend: Optional[Decimal] = None
    total_spend: Optional[Decimal] = None
    impressions: Optional[int] = None
    clicks: Optional[int] = None


class AdsAnalyticsResponse(BaseModel):
    period_start: date
    period_end: date
    shopify_currency: str = "USD"
    currencies_aligned: bool = True
    currency_note: Optional[str] = None
    total_ad_spend: Optional[Decimal] = None
    total_impressions: Optional[int] = None
    total_clicks: Optional[int] = None
    blended_ctr: Optional[Decimal] = None
    blended_cpc: Optional[Decimal] = None
    shopify_revenue: Decimal = Decimal("0.00")
    shopify_gross_profit: Optional[Decimal] = None
    store_mer: Optional[Decimal] = None
    contribution_profit_after_ad_spend: Optional[Decimal] = None
    google_ads: AdPlatformSummary
    meta_ads: AdPlatformSummary
    campaigns: List[AdCampaignPerformance]
    daily_trends: List[AdDailyTrendPoint]
