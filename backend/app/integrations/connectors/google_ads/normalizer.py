"""Normalize Google Ads GAQL campaign rows into AdPerformanceMetric records."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from app.models.ads import AdPerformanceMetric


def _to_int(val: Any) -> Optional[int]:
    if val is None or val == "":
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _to_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        return Decimal(str(val))
    except Exception:
        return None


def normalize_google_ads_rows(
    rows: List[Dict[str, Any]],
    store_id: uuid.UUID,
    connection_id: Optional[uuid.UUID],
    ad_account_id: str,
) -> List[AdPerformanceMetric]:
    """Aggregate Google Ads GAQL rows to daily campaign AdPerformanceMetric records.

    Converts metrics.cost_micros / 1,000,000 to account currency spend.
    Preserves attributed conversions separately from Shopify orders/revenue.
    """
    if not rows:
        return []

    grouped: Dict[Tuple[str, str, date], Dict[str, Any]] = defaultdict(
        lambda: {
            "campaign_name": "Unnamed Campaign",
            "campaign_status": None,
            "ad_group_name": None,
            "ad_group_status": None,
            "currency": "USD",
            "account_timezone": None,
            "impressions": 0,
            "has_impressions": False,
            "clicks": 0,
            "has_clicks": False,
            "cost_micros": 0,
            "has_cost": False,
            "conversions": Decimal("0"),
            "has_conversions": False,
            "conversion_value": Decimal("0"),
            "has_conversion_value": False,
            "devices": set(),
            "networks": set(),
        }
    )

    for row in rows:
        if not isinstance(row, dict):
            continue
        customer = row.get("customer") or {}
        campaign = row.get("campaign") or {}
        ad_group = row.get("adGroup") or row.get("ad_group") or {}
        segments = row.get("segments") or {}
        metrics = row.get("metrics") or {}

        campaign_id = str(campaign.get("id") or "").strip()
        ad_group_id = str(ad_group.get("id") or "").strip()
        date_str = str(segments.get("date") or "").strip()
        if not campaign_id or not date_str:
            continue
        try:
            rep_date = date.fromisoformat(date_str[:10])
        except ValueError:
            continue

        bucket = grouped[(campaign_id, ad_group_id, rep_date)]
        if campaign.get("name"):
            bucket["campaign_name"] = str(campaign["name"])
        if campaign.get("status"):
            bucket["campaign_status"] = str(campaign["status"])
        if ad_group.get("name"):
            bucket["ad_group_name"] = str(ad_group["name"])
        if ad_group.get("status"):
            bucket["ad_group_status"] = str(ad_group["status"])
        if customer.get("currencyCode") or customer.get("currency_code"):
            bucket["currency"] = str(customer.get("currencyCode") or customer.get("currency_code"))
        if customer.get("timeZone") or customer.get("time_zone"):
            bucket["account_timezone"] = str(customer.get("timeZone") or customer.get("time_zone"))

        imp = _to_int(metrics.get("impressions"))
        if imp is not None:
            bucket["impressions"] += imp
            bucket["has_impressions"] = True

        clk = _to_int(metrics.get("clicks"))
        if clk is not None:
            bucket["clicks"] += clk
            bucket["has_clicks"] = True

        cost_micros = _to_int(metrics.get("costMicros") if "costMicros" in metrics else metrics.get("cost_micros"))
        if cost_micros is not None:
            bucket["cost_micros"] += cost_micros
            bucket["has_cost"] = True

        conv = _to_decimal(metrics.get("conversions"))
        if conv is not None:
            bucket["conversions"] += conv
            bucket["has_conversions"] = True

        conv_val = _to_decimal(
            metrics.get("conversionsValue")
            if "conversionsValue" in metrics
            else metrics.get("conversions_value")
        )
        if conv_val is not None:
            bucket["conversion_value"] += conv_val
            bucket["has_conversion_value"] = True

        if segments.get("device"):
            bucket["devices"].add(str(segments["device"]))
        net = segments.get("adNetworkType") or segments.get("ad_network_type")
        if net:
            bucket["networks"].add(str(net))

    records: List[AdPerformanceMetric] = []
    for (campaign_id, ad_group_id, rep_date), b in grouped.items():
        spend = (
            Decimal(str(round(b["cost_micros"] / 1_000_000.0, 2)))
            if b["has_cost"]
            else None
        )
        impr = b["impressions"] if b["has_impressions"] else None
        clks = b["clicks"] if b["has_clicks"] else None

        ctr: Optional[Decimal] = None
        if impr is not None and impr > 0 and clks is not None:
            ctr = Decimal(str(round((clks / impr) * 100, 4)))

        cpc: Optional[Decimal] = None
        if spend is not None and clks is not None and clks > 0:
            cpc = Decimal(str(round(float(spend) / clks, 4)))

        device_cat = next(iter(b["devices"])) if len(b["devices"]) == 1 else ("MULTI" if b["devices"] else None)
        network = next(iter(b["networks"])) if len(b["networks"]) == 1 else ("MULTI" if b["networks"] else None)

        records.append(
            AdPerformanceMetric(
                store_id=store_id,
                connection_id=connection_id,
                provider="google_ads",
                ad_account_id=ad_account_id,
                campaign_id=campaign_id,
                campaign_name=b["campaign_name"][:500],
                campaign_status=b["campaign_status"],
                ad_set_id=ad_group_id,
                ad_set_name=(
                    b["ad_group_name"][:500] if b["ad_group_name"] else None
                ),
                ad_id="",
                report_date=rep_date,
                impressions=impr,
                reach=None,
                clicks=clks,
                link_clicks=None,
                spend=spend,
                currency=b["currency"][:10],
                ctr=ctr,
                cpc=cpc,
                frequency=None,
                attributed_conversions=(
                    Decimal(str(round(float(b["conversions"]), 4))) if b["has_conversions"] else None
                ),
                attributed_conversion_value=(
                    Decimal(str(round(float(b["conversion_value"]), 2))) if b["has_conversion_value"] else None
                ),
                conversion_actions_json=None,
                attribution_window="google_ads_default",
                account_timezone=b["account_timezone"],
                device_category=device_cat,
                network_type=network,
            )
        )

    return records
