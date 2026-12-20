"""PostHog raw event normalizer into ExternalAnalyticsMetric records."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.models.analytics import ExternalAnalyticsMetric

# Default case-insensitive mapping from FunnelLeak stages to common PostHog event names
DEFAULT_STAGE_EVENTS: Dict[str, Set[str]] = {
    "page_views": {"$pageview", "page_viewed", "pageview"},
    "product_views": {"product viewed", "product_viewed", "view_item", "viewed product"},
    "add_to_carts": {"product added", "added to cart", "product_added_to_cart", "add_to_cart"},
    "checkouts": {"checkout started", "checkout_started", "begin_checkout", "initiated checkout"},
    "purchases": {"order completed", "purchase", "checkout_completed", "completed order"},
}


def build_event_lookup(custom_mapping: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Build a lowercase event_name -> FunnelLeak stage lookup table."""
    lookup: Dict[str, str] = {}
    for stage, names in DEFAULT_STAGE_EVENTS.items():
        for name in names:
            lookup[name.lower()] = stage

    if custom_mapping:
        for key, val in custom_mapping.items():
            if not key or not val:
                continue
            key_l = key.strip().lower()
            val_l = val.strip().lower()
            if key_l in DEFAULT_STAGE_EVENTS:
                lookup[val_l] = key_l
            elif val_l in DEFAULT_STAGE_EVENTS:
                lookup[key_l] = val_l
    return lookup


def _parse_event_date(raw_ts: Any) -> date:
    if isinstance(raw_ts, datetime):
        parsed = raw_ts
    elif isinstance(raw_ts, str):
        try:
            parsed = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"Invalid PostHog event timestamp: {raw_ts!r}") from exc
    else:
        raise ValueError("PostHog event timestamp is missing or invalid.")

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date()


def _extract_device(props: Dict[str, Any]) -> str:
    raw = props.get("$device_type") or props.get("device_type") or props.get("device_category")
    if not raw or not isinstance(raw, str):
        return "unknown"
    return raw.strip().lower()


def _extract_source(props: Dict[str, Any]) -> str:
    raw = (
        props.get("$utm_source")
        or props.get("utm_source")
        or props.get("$referring_domain")
        or props.get("referring_domain")
    )
    if not raw or not isinstance(raw, str):
        return "direct"
    cleaned = raw.strip().lower()
    if cleaned in ("$direct", "direct", ""):
        return "direct"
    return cleaned[:250]


def normalize_posthog_events(
    events: List[Dict[str, Any]],
    store_id: uuid.UUID,
    custom_mapping: Optional[Dict[str, str]] = None,
) -> List[ExternalAnalyticsMetric]:
    """Normalize raw PostHog events into daily ExternalAnalyticsMetric rows.

    Preserves missing metrics as None (unavailable) rather than fabricating zeros.
    """
    if not events:
        return []

    lookup = build_event_lookup(custom_mapping)
    observed_stages: Set[str] = set()
    has_any_session_id = False

    buckets: Dict[Tuple[date, str, Optional[str]], Dict[str, Any]] = defaultdict(
        lambda: {
            "users": set(),
            "sessions": set(),
            "stage_counts": defaultdict(int),
            "raw_counts": defaultdict(int),
        }
    )

    for ev in events:
        if not isinstance(ev, dict):
            continue
        ev_name = str(ev.get("event") or "").strip()
        if not ev_name:
            continue

        ev_date = _parse_event_date(ev.get("timestamp"))
        distinct_id = ev.get("distinct_id")
        props = ev.get("properties") if isinstance(ev.get("properties"), dict) else {}
        session_id = props.get("$session_id") or props.get("session_id")
        device = _extract_device(props)
        source = _extract_source(props)

        stage = lookup.get(ev_name.lower())
        if stage:
            observed_stages.add(stage)
        if session_id:
            has_any_session_id = True

        keys = [
            (ev_date, "overall", None),
            (ev_date, "device", device),
            (ev_date, "source", source),
        ]
        for key in keys:
            bucket = buckets[key]
            if distinct_id:
                bucket["users"].add(str(distinct_id))
            if session_id:
                bucket["sessions"].add(str(session_id))
            if stage:
                bucket["stage_counts"][stage] += 1
            if key[1] == "overall":
                bucket["raw_counts"][ev_name] += 1

    metrics: List[ExternalAnalyticsMetric] = []
    for (rep_date, dim_type, dim_val), data in buckets.items():
        sc = data["stage_counts"]
        metrics.append(
            ExternalAnalyticsMetric(
                store_id=store_id,
                provider="posthog",
                report_date=rep_date,
                dimension_type=dim_type,
                dimension_value=dim_val,
                sessions=len(data["sessions"]) if has_any_session_id and data["sessions"] else None,
                users=len(data["users"]) if data["users"] else None,
                page_views=sc["page_views"] if "page_views" in observed_stages else None,
                product_views=sc["product_views"] if "product_views" in observed_stages else None,
                add_to_carts=sc["add_to_carts"] if "add_to_carts" in observed_stages else None,
                checkouts=sc["checkouts"] if "checkouts" in observed_stages else None,
                purchases=sc["purchases"] if "purchases" in observed_stages else None,
                raw_event_counts=dict(data["raw_counts"]) if dim_type == "overall" else None,
            )
        )

    return metrics


def _parse_hogql_date(val: Any) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        parsed = val
    elif isinstance(val, str):
        try:
            return date.fromisoformat(val[:10])
        except ValueError as exc:
            raise ValueError(f"Invalid PostHog report date: {val!r}") from exc
    else:
        raise ValueError("PostHog report date is missing or invalid.")

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date()


def _rows_to_dicts(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    columns = payload.get("columns") or []
    results = payload.get("results") or []
    rows: List[Dict[str, Any]] = []
    for item in results:
        if isinstance(item, dict):
            rows.append(item)
        elif isinstance(item, (list, tuple)) and columns:
            rows.append(dict(zip(columns, item)))
    return rows


def normalize_hogql_results(
    store_id: uuid.UUID,
    connection_id: Optional[uuid.UUID],
    provider_property_id: str,
    overall_payload: Dict[str, Any],
    device_payload: Optional[Dict[str, Any]] = None,
    source_payload: Optional[Dict[str, Any]] = None,
    product_payload: Optional[Dict[str, Any]] = None,
    product_lookup: Optional[Dict[str, uuid.UUID]] = None,
) -> Tuple[List[ExternalAnalyticsMetric], bool]:
    """Normalize PostHog HogQL Query API responses into ExternalAnalyticsMetric rows.

    Returns (metrics, supports_product_level).
    Never infers sessions from distinct_id and never assigns unmapped events to arbitrary Shopify products.
    """
    overall_rows = _rows_to_dicts(overall_payload)
    device_rows = _rows_to_dicts(device_payload or {})
    source_rows = _rows_to_dicts(source_payload or {})
    product_rows = _rows_to_dicts(product_payload or {})

    # Determine which behavioral stages were actually observed across the dataset
    observed_stages: Set[str] = set()
    has_session_ids = False
    for row in overall_rows:
        if int(row.get("session_id_events") or 0) > 0:
            has_session_ids = True
        for stage in ("page_views", "product_views", "add_to_carts", "checkouts", "purchases"):
            if int(row.get(stage) or 0) > 0:
                observed_stages.add(stage)

    metrics: List[ExternalAnalyticsMetric] = []

    def _build_metric(
        row: Dict[str, Any],
        dim_type: str,
        dim_val: str,
        product_id: Optional[uuid.UUID] = None,
        mapping_level: str = "store_only",
    ) -> ExternalAnalyticsMetric:
        rep_date = _parse_hogql_date(row.get("report_date"))
        sess_events = int(row.get("session_id_events") or 0)
        sessions = int(row.get("sessions") or 0) if (has_session_ids and sess_events > 0) else None
        users_val = row.get("users")
        users = int(users_val) if users_val is not None else None

        return ExternalAnalyticsMetric(
            store_id=store_id,
            connection_id=connection_id,
            provider="posthog",
            provider_property_id=provider_property_id or "",
            product_id=product_id,
            mapping_level=mapping_level,
            report_date=rep_date,
            dimension_type=dim_type,
            dimension_value=(dim_val or "")[:255],
            sessions=sessions,
            users=users,
            page_views=int(row.get("page_views") or 0) if "page_views" in observed_stages else None,
            product_views=int(row.get("product_views") or 0) if "product_views" in observed_stages else None,
            add_to_carts=int(row.get("add_to_carts") or 0) if "add_to_carts" in observed_stages else None,
            checkouts=int(row.get("checkouts") or 0) if "checkouts" in observed_stages else None,
            purchases=int(row.get("purchases") or 0) if "purchases" in observed_stages else None,
        )

    for row in overall_rows:
        metrics.append(_build_metric(row, "overall", "", mapping_level="store_only"))

    for row in device_rows:
        dim_val = str(row.get("dimension_value") or "unknown").strip().lower()
        metrics.append(_build_metric(row, "device", dim_val, mapping_level="store_only"))

    for row in source_rows:
        dim_val = str(row.get("dimension_value") or "direct").strip().lower()
        metrics.append(_build_metric(row, "source", dim_val, mapping_level="store_only"))

    supports_product_level = False
    lookup = product_lookup or {}
    # Deduplicate product rows per (report_date, dim_val) if variant and product map to same key
    seen_product_keys: Set[Tuple[date, str]] = set()
    for row in product_rows:
        ext_prod = str(row.get("external_product_id") or "").strip()
        ext_var = str(row.get("external_variant_id") or "").strip()
        if not ext_prod and not ext_var:
            continue

        matched_product_id = lookup.get(ext_prod) or lookup.get(ext_var)
        if matched_product_id is not None:
            supports_product_level = True
            m_level = "product_mapped"
            dim_val = f"product:{matched_product_id}"
        else:
            m_level = "unmapped_product"
            dim_val = f"ext:{ext_prod or ext_var}"

        rep_date = _parse_hogql_date(row.get("report_date"))
        dedup_key = (rep_date, dim_val)
        if dedup_key in seen_product_keys:
            continue
        seen_product_keys.add(dedup_key)

        metrics.append(
            _build_metric(
                row,
                "product",
                dim_val,
                product_id=matched_product_id,
                mapping_level=m_level,
            )
        )

    return metrics, supports_product_level
