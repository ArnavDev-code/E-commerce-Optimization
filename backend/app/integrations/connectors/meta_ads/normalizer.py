"""Normalize Meta Ads Insights rows into AdPerformanceMetric records."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.models.ads import AdPerformanceMetric

_PURCHASE_ACTION_TYPES = {
    "purchase",
    "omni_purchase",
    "offsite_conversion.fb_pixel_purchase",
}


def _opt_int(val: Any) -> Optional[int]:
    if val is None or val == "":
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _opt_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        return Decimal(str(val))
    except Exception:
        return None


def _extract_attributed_purchases(
    actions: Any,
    action_values: Any,
) -> tuple[Optional[Decimal], Optional[Decimal], Optional[Dict[str, Any]]]:
    """Extract platform-attributed purchase conversions and value without mixing with Shopify orders."""
    actions_list = actions if isinstance(actions, list) else []
    values_list = action_values if isinstance(action_values, list) else []

    if not actions_list and not values_list:
        return None, None, None

    # Prefer omni_purchase > offsite_conversion.fb_pixel_purchase > purchase (avoid summing duplicates)
    action_map: Dict[str, Decimal] = {}
    for item in actions_list:
        if isinstance(item, dict) and item.get("action_type"):
            val = _opt_decimal(item.get("7d_click"))
            if val is None:
                val = _opt_decimal(item.get("value"))
            if val is not None:
                action_map[str(item["action_type"])] = val

    value_map: Dict[str, Decimal] = {}
    for item in values_list:
        if isinstance(item, dict) and item.get("action_type"):
            val = _opt_decimal(item.get("7d_click"))
            if val is None:
                val = _opt_decimal(item.get("value"))
            if val is not None:
                value_map[str(item["action_type"])] = val

    attr_conv: Optional[Decimal] = None
    for preferred in ("omni_purchase", "offsite_conversion.fb_pixel_purchase", "purchase"):
        if preferred in action_map:
            attr_conv = action_map[preferred]
            break

    attr_val: Optional[Decimal] = None
    for preferred in ("omni_purchase", "offsite_conversion.fb_pixel_purchase", "purchase"):
        if preferred in value_map:
            attr_val = Decimal(str(round(float(value_map[preferred]), 2)))
            break

    summary_json = {
        "action_attribution_windows": ["7d_click"],
        "actions": actions_list,
        "action_values": values_list,
    }
    return attr_conv, attr_val, summary_json


def normalize_meta_insights(
    rows: List[Dict[str, Any]],
    store_id: uuid.UUID,
    connection_id: Optional[uuid.UUID],
    ad_account_id: str,
    currency: str = "USD",
    account_timezone: Optional[str] = None,
) -> List[AdPerformanceMetric]:
    """Normalize Meta Insights rows into AdPerformanceMetric records.

    Distinguishes unavailable metrics (None) from zero and preserves native currency/attribution.
    """
    records: List[AdPerformanceMetric] = []
    seen_keys = set()

    for row in rows:
        if not isinstance(row, dict):
            continue
        campaign_id = str(row.get("campaign_id") or "").strip()
        date_str = str(row.get("date_start") or "").strip()
        if not campaign_id or not date_str:
            continue
        try:
            rep_date = date.fromisoformat(date_str[:10])
        except ValueError:
            continue

        ad_set_id = str(row.get("adset_id") or "").strip()
        ad_id = str(row.get("ad_id") or "").strip()
        dedup_key = (ad_account_id, campaign_id, ad_set_id, ad_id, rep_date)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        spend_dec = _opt_decimal(row.get("spend"))
        attr_conv, attr_val, conv_json = _extract_attributed_purchases(
            row.get("actions"),
            row.get("action_values"),
        )

        records.append(
            AdPerformanceMetric(
                store_id=store_id,
                connection_id=connection_id,
                provider="meta_ads",
                ad_account_id=ad_account_id,
                campaign_id=campaign_id,
                campaign_name=str(row.get("campaign_name") or "Unnamed Campaign")[:500],
                ad_set_id=ad_set_id,
                ad_set_name=str(row["adset_name"])[:500] if row.get("adset_name") else None,
                ad_id=ad_id,
                report_date=rep_date,
                impressions=_opt_int(row.get("impressions")),
                reach=_opt_int(row.get("reach")),
                clicks=_opt_int(row.get("clicks")),
                link_clicks=_opt_int(row.get("inline_link_clicks")),
                spend=(
                    Decimal(str(round(float(spend_dec), 2)))
                    if spend_dec is not None
                    else None
                ),
                currency=(currency or "USD")[:10],
                ctr=_opt_decimal(row.get("ctr")),
                cpc=_opt_decimal(row.get("cpc")),
                frequency=_opt_decimal(row.get("frequency")),
                attributed_conversions=attr_conv,
                attributed_conversion_value=attr_val,
                conversion_actions_json=conv_json,
                attribution_window="7d_click",
                account_timezone=account_timezone,
            )
        )

    return records
