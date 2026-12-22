"""Analytics endpoints for store-level overview, dashboard, and funnel visualizations."""

from datetime import date, timedelta
from typing import Annotated, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.auth import get_current_store
from app.database import get_db
from app.engine.analytics_engine import AnalyticsEngine
from app.models.store import ConnectedStore
from app.schemas.analytics import (
    AdsAnalyticsResponse,
    AnalyticsOverviewResponse,
    DashboardOverviewResponse,
    FunnelAnalyticsResponse,
)

router = APIRouter(prefix="/analytics", tags=["Analytics"])


def _resolve_date_range(
    days: int,
    start_date: Optional[date],
    end_date: Optional[date],
) -> Tuple[date, date]:
    if start_date is not None or end_date is not None:
        if start_date is None or end_date is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Both start_date and end_date must be provided for custom date ranges.",
            )
        if start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="start_date must be on or before end_date.",
            )
        if (end_date - start_date).days > 365:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Custom date range cannot exceed 365 days.",
            )
        return start_date, end_date

    resolved_end = date.today()
    resolved_start = resolved_end if days == 0 else (resolved_end - timedelta(days=days))
    return resolved_start, resolved_end


@router.get("/dashboard", response_model=DashboardOverviewResponse)
def get_analytics_dashboard(
    days: Annotated[int, Query(ge=0, le=90, description="Preset period in days (0=today, 7, 30, 90)")] = 30,
    start_date: Annotated[Optional[date], Query(description="Custom range start date (YYYY-MM-DD)")] = None,
    end_date: Annotated[Optional[date], Query(description="Custom range end date (YYYY-MM-DD)")] = None,
    data_source: Annotated[Optional[str], Query(description="pixel|ga4|posthog|shopify|auto")] = None,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> DashboardOverviewResponse:
    """Get complete merchant-scoped Overview Dashboard metrics, trends, funnel, products, leaks, recs, and health."""
    resolved_start, resolved_end = _resolve_date_range(days, start_date, end_date)
    engine = AnalyticsEngine(db, store.id)
    return engine.compute_dashboard_overview(
        resolved_start, resolved_end, data_source=data_source
    )


@router.get("/overview", response_model=AnalyticsOverviewResponse)
def get_analytics_overview(
    days: Annotated[int, Query(ge=0, le=90, description="Reporting period in days")] = 30,
    start_date: Annotated[Optional[date], Query(description="Custom range start date (YYYY-MM-DD)")] = None,
    end_date: Annotated[Optional[date], Query(description="Custom range end date (YYYY-MM-DD)")] = None,
    data_source: Annotated[Optional[str], Query(description="pixel|ga4|posthog|shopify|auto")] = None,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> AnalyticsOverviewResponse:
    """Get calculated store-level KPIs (sessions, revenue, AOV, conversion rate, gross profit).

    All figures are computed deterministically from underlying events and orders.
    """
    resolved_start, resolved_end = _resolve_date_range(days, start_date, end_date)
    engine = AnalyticsEngine(db, store.id)
    return engine.compute_overview_kpis(resolved_start, resolved_end, data_source=data_source)


@router.get("/funnel", response_model=FunnelAnalyticsResponse)
def get_funnel_analytics(
    days: Annotated[int, Query(ge=0, le=90, description="Reporting period in days")] = 30,
    start_date: Annotated[Optional[date], Query(description="Custom range start date (YYYY-MM-DD)")] = None,
    end_date: Annotated[Optional[date], Query(description="Custom range end date (YYYY-MM-DD)")] = None,
    data_source: Annotated[Optional[str], Query(description="pixel|ga4|posthog|shopify|auto")] = None,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> FunnelAnalyticsResponse:
    """Get calculated funnel progression stages and device/traffic segmentations."""
    resolved_start, resolved_end = _resolve_date_range(days, start_date, end_date)
    engine = AnalyticsEngine(db, store.id)
    return engine.compute_funnel_breakdown(resolved_start, resolved_end, data_source=data_source)


@router.get("/ads", response_model=AdsAnalyticsResponse)
def get_ads_analytics(
    days: Annotated[int, Query(ge=0, le=90, description="Preset period in days")] = 30,
    start_date: Annotated[Optional[date], Query(description="Custom range start date (YYYY-MM-DD)")] = None,
    end_date: Annotated[Optional[date], Query(description="Custom range end date (YYYY-MM-DD)")] = None,
    provider: Annotated[Optional[str], Query(description="google_ads|meta_ads|all")] = None,
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> AdsAnalyticsResponse:
    """Get Google Ads and Meta Ads performance, campaign breakdown, MER, and contribution profit."""
    resolved_start, resolved_end = _resolve_date_range(days, start_date, end_date)
    engine = AnalyticsEngine(db, store.id)
    return engine.compute_ads_analytics(
        resolved_start,
        resolved_end,
        provider_filter=provider if provider in ("google_ads", "meta_ads") else None,
    )
