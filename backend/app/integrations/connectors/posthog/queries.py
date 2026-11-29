"""Server-generated, strictly validated HogQL queries for PostHog Query API."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from app.integrations.connectors.posthog.normalizer import DEFAULT_STAGE_EVENTS

# Strict allowlist patterns to prevent HogQL injection from merchant config
_EVENT_NAME_RE = re.compile(r"^[a-zA-Z0-9_.$ :-]{1,100}$")
_PROP_KEY_RE = re.compile(r"^[a-zA-Z0-9_.$]{1,80}$")


def validate_event_name(name: str) -> str:
    """Validate an event name before including it in a server-generated HogQL literal."""
    cleaned = (name or "").strip()
    if not _EVENT_NAME_RE.match(cleaned):
        raise ValueError(f"Invalid PostHog event name: {name!r}")
    return cleaned


def validate_property_key(key: str) -> str:
    """Validate a PostHog event property key (e.g. 'product_id', '$device_type')."""
    cleaned = (key or "").strip()
    if not _PROP_KEY_RE.match(cleaned):
        raise ValueError(f"Invalid PostHog property key: {key!r}")
    return cleaned


def resolve_stage_event_lists(
    custom_mapping: Optional[Dict[str, str]] = None,
) -> Dict[str, List[str]]:
    """Return validated event name lists per FunnelLeak stage."""
    stages: Dict[str, set[str]] = {
        k: set(v) for k, v in DEFAULT_STAGE_EVENTS.items()
    }
    if custom_mapping:
        for key, val in custom_mapping.items():
            if not key or not val:
                continue
            k_l = key.strip().lower()
            if k_l in stages:
                stages[k_l].add(validate_event_name(val))
            elif val.strip().lower() in stages:
                stages[val.strip().lower()].add(validate_event_name(key))

    return {stage: sorted(validate_event_name(n) for n in names) for stage, names in stages.items()}


def _in_clause(event_names: Iterable[str]) -> str:
    quoted = ", ".join(f"'{validate_event_name(n)}'" for n in event_names)
    return f"({quoted})"


def _utc_bounds(start_date: date, end_date: date) -> Tuple[str, str]:
    start_dt = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(end_date, time.max, tzinfo=timezone.utc)
    return start_dt.strftime("%Y-%m-%d %H:%M:%S"), end_dt.strftime("%Y-%m-%d %H:%M:%S")


def build_daily_overall_query(
    start_date: date,
    end_date: date,
    custom_mapping: Optional[Dict[str, str]] = None,
) -> str:
    """Build HogQL query for daily UTC store-level behavioral aggregates."""
    s_iso, e_iso = _utc_bounds(start_date, end_date)
    stages = resolve_stage_event_lists(custom_mapping)

    return f"""
SELECT
    toDate(toTimeZone(timestamp, 'UTC')) AS report_date,
    uniqExact(distinct_id) AS users,
    uniqExactIf(properties.$session_id, properties.$session_id IS NOT NULL AND toString(properties.$session_id) != '') AS sessions,
    countIf(properties.$session_id IS NOT NULL AND toString(properties.$session_id) != '') AS session_id_events,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['page_views'])}) AS page_views,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['product_views'])}) AS product_views,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['add_to_carts'])}) AS add_to_carts,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['checkouts'])}) AS checkouts,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['purchases'])}) AS purchases
FROM events
WHERE timestamp >= toDateTime('{s_iso}', 'UTC')
  AND timestamp <= toDateTime('{e_iso}', 'UTC')
GROUP BY report_date
ORDER BY report_date ASC
""".strip()


def build_dimension_query(
    start_date: date,
    end_date: date,
    dimension: str,
    custom_mapping: Optional[Dict[str, str]] = None,
) -> str:
    """Build HogQL query for daily device or traffic source breakdowns."""
    s_iso, e_iso = _utc_bounds(start_date, end_date)
    stages = resolve_stage_event_lists(custom_mapping)

    if dimension == "device":
        dim_expr = "lower(coalesce(nullIf(toString(properties.$device_type), ''), 'unknown'))"
    elif dimension == "source":
        dim_expr = (
            "lower(coalesce("
            "nullIf(toString(properties.$utm_source), ''), "
            "nullIf(toString(properties.$referring_domain), ''), "
            "'direct'))"
        )
    else:
        raise ValueError(f"Unsupported HogQL dimension: {dimension}")

    return f"""
SELECT
    toDate(toTimeZone(timestamp, 'UTC')) AS report_date,
    {dim_expr} AS dimension_value,
    uniqExact(distinct_id) AS users,
    uniqExactIf(properties.$session_id, properties.$session_id IS NOT NULL AND toString(properties.$session_id) != '') AS sessions,
    countIf(properties.$session_id IS NOT NULL AND toString(properties.$session_id) != '') AS session_id_events,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['page_views'])}) AS page_views,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['product_views'])}) AS product_views,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['add_to_carts'])}) AS add_to_carts,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['checkouts'])}) AS checkouts,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['purchases'])}) AS purchases
FROM events
WHERE timestamp >= toDateTime('{s_iso}', 'UTC')
  AND timestamp <= toDateTime('{e_iso}', 'UTC')
GROUP BY report_date, dimension_value
ORDER BY report_date ASC
LIMIT 500
""".strip()


def build_product_query(
    start_date: date,
    end_date: date,
    custom_mapping: Optional[Dict[str, str]] = None,
    product_id_property: Optional[str] = None,
    variant_id_property: Optional[str] = None,
) -> str:
    """Build HogQL query for product-level behavioral metrics where product IDs exist."""
    s_iso, e_iso = _utc_bounds(start_date, end_date)
    stages = resolve_stage_event_lists(custom_mapping)

    prod_candidates: List[str] = []
    if product_id_property:
        prod_candidates.append(validate_property_key(product_id_property))
    for default_key in ("shopify_product_id", "$product_id", "product_id"):
        if default_key not in prod_candidates:
            prod_candidates.append(default_key)

    var_candidates: List[str] = []
    if variant_id_property:
        var_candidates.append(validate_property_key(variant_id_property))
    for default_key in ("shopify_variant_id", "$variant_id", "variant_id"):
        if default_key not in var_candidates:
            var_candidates.append(default_key)

    prod_coalesce = ", ".join(f"nullIf(toString(properties.{k}), '')" for k in prod_candidates)
    var_coalesce = ", ".join(f"nullIf(toString(properties.{k}), '')" for k in var_candidates)

    funnel_events = (
        stages["product_views"]
        + stages["add_to_carts"]
        + stages["checkouts"]
        + stages["purchases"]
    )

    return f"""
SELECT
    toDate(toTimeZone(timestamp, 'UTC')) AS report_date,
    coalesce({prod_coalesce}, '') AS external_product_id,
    coalesce({var_coalesce}, '') AS external_variant_id,
    uniqExact(distinct_id) AS users,
    uniqExactIf(properties.$session_id, properties.$session_id IS NOT NULL AND toString(properties.$session_id) != '') AS sessions,
    countIf(properties.$session_id IS NOT NULL AND toString(properties.$session_id) != '') AS session_id_events,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['product_views'])}) AS product_views,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['add_to_carts'])}) AS add_to_carts,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['checkouts'])}) AS checkouts,
    countIf(lower(event) IN {_in_clause(n.lower() for n in stages['purchases'])}) AS purchases
FROM events
WHERE timestamp >= toDateTime('{s_iso}', 'UTC')
  AND timestamp <= toDateTime('{e_iso}', 'UTC')
  AND lower(event) IN {_in_clause(n.lower() for n in funnel_events)}
  AND (coalesce({prod_coalesce}, '') != '' OR coalesce({var_coalesce}, '') != '')
GROUP BY report_date, external_product_id, external_variant_id
ORDER BY report_date ASC
LIMIT 1000
""".strip()
