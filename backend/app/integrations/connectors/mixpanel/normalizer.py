"""Turn Mixpanel per-event daily counts into ExternalAnalyticsMetric rows."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Dict, List, Optional, Set

from app.models.analytics import ExternalAnalyticsMetric

STAGES = ("page_views", "product_views", "add_to_carts", "checkouts", "purchases")

# Common Mixpanel / Segment-spec / GA-style names for each funnel stage (case-insensitive).
DEFAULT_STAGE_EVENTS: Dict[str, Set[str]] = {
    "page_views": {"$mp_web_page_view", "page view", "page viewed", "pageview", "page_view"},
    "product_views": {"product viewed", "product_viewed", "viewed product", "view_item", "view item"},
    "add_to_carts": {"product added", "added to cart", "add to cart", "add_to_cart", "product_added_to_cart"},
    "checkouts": {"checkout started", "checkout_started", "begin_checkout", "initiated checkout"},
    "purchases": {"order completed", "purchase", "checkout_completed", "completed order"},
}

MAX_EVENTS_PER_STAGE = 3


def build_event_lookup(custom_mapping: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Lowercase event name -> funnel stage. ``custom_mapping`` is ``{stage: event}`` (or reversed)."""
    lookup: Dict[str, str] = {}
    for stage, names in DEFAULT_STAGE_EVENTS.items():
        for name in names:
            lookup[name.lower()] = stage
    for key, val in (custom_mapping or {}).items():
        if not key or not val:
            continue
        key_l, val_l = key.strip().lower(), val.strip().lower()
        if key_l in DEFAULT_STAGE_EVENTS:
            lookup[val_l] = key_l
        elif val_l in DEFAULT_STAGE_EVENTS:
            lookup[key_l] = val_l
    return lookup


def match_events_to_stages(
    available_events: List[str],
    custom_mapping: Optional[Dict[str, str]] = None,
) -> Dict[str, List[str]]:
    """Project event names (original casing) grouped by the funnel stage they feed."""
    lookup = build_event_lookup(custom_mapping)
    matched: Dict[str, List[str]] = {}
    for name in available_events:
        stage = lookup.get(name.strip().lower())
        if stage and len(matched.setdefault(stage, [])) < MAX_EVENTS_PER_STAGE:
            matched[stage].append(name)
    return {stage: names for stage, names in matched.items() if names}


def clean_source(raw: Optional[str]) -> str:
    value = (raw or "").strip().lower()
    if value in ("", "undefined", "null", "none", "$direct", "direct"):
        return "direct"
    return value[:250]


def build_metrics(
    store_id: uuid.UUID,
    connection_id: Optional[uuid.UUID],
    project_id: str,
    start_date: date,
    end_date: date,
    overall: Dict[str, Dict[date, int]],
    by_source: Dict[str, Dict[str, Dict[date, int]]],
) -> List[ExternalAnalyticsMetric]:
    """Build daily rows.

    ``overall``  = ``{stage: {date: count}}`` for stages whose events exist in the project.
    ``by_source`` = ``{stage: {source: {date: count}}}``.
    A stage with no matching event stays ``None`` (unavailable), never a fabricated zero.
    Sessions are not available from Mixpanel's event counts and stay ``None``.
    """
    metrics: List[ExternalAnalyticsMetric] = []

    def _row(day: date, dim_type: str, dim_val: str, counts: Dict[str, int]) -> ExternalAnalyticsMetric:
        return ExternalAnalyticsMetric(
            store_id=store_id,
            connection_id=connection_id,
            provider="mixpanel",
            provider_property_id=project_id,
            mapping_level="store_only",
            report_date=day,
            dimension_type=dim_type,
            dimension_value=dim_val[:255],
            sessions=None,
            users=None,
            **{stage: counts.get(stage) for stage in STAGES},
        )

    days: List[date] = []
    cursor = start_date
    while cursor <= end_date:
        days.append(cursor)
        cursor = date.fromordinal(cursor.toordinal() + 1)

    for day in days:
        counts = {stage: per_day.get(day, 0) for stage, per_day in overall.items()}
        metrics.append(_row(day, "overall", "", counts))

    sources: Dict[str, Dict[str, Dict[date, int]]] = {}
    for stage, segments in by_source.items():
        for raw_source, per_day in segments.items():
            merged = sources.setdefault(clean_source(raw_source), {}).setdefault(stage, {})
            for day, count in per_day.items():
                merged[day] = merged.get(day, 0) + count

    for source, stage_days in sources.items():
        for day in days:
            counts = {
                stage: stage_days[stage].get(day, 0)
                for stage in overall
                if stage in stage_days
            }
            if any(counts.values()):
                metrics.append(_row(day, "source", source, counts))

    return metrics
