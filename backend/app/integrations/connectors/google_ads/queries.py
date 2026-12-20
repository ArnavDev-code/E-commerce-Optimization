"""Server-generated, validated GAQL queries for Google Ads API v26."""

from __future__ import annotations

import re
from datetime import date

_CUSTOMER_ID_RE = re.compile(r"^\d{6,14}$")


def normalize_customer_id(customer_id: str) -> str:
    """Strip dashes/prefixes and validate a Google Ads numeric customer ID."""
    cleaned = (customer_id or "").strip().replace("customers/", "").replace("-", "")
    if not _CUSTOMER_ID_RE.match(cleaned):
        raise ValueError(f"Invalid Google Ads customer ID: {customer_id!r}")
    return cleaned


def build_customer_clients_query() -> str:
    """GAQL query to discover accessible client accounts and manager hierarchy."""
    return """
SELECT
  customer_client.client_customer,
  customer_client.id,
  customer_client.descriptive_name,
  customer_client.currency_code,
  customer_client.time_zone,
  customer_client.manager,
  customer_client.level,
  customer_client.status
FROM customer_client
WHERE customer_client.status = 'ENABLED'
""".strip()


def build_customer_account_query() -> str:
    """GAQL query that works for an accessible customer or manager account."""
    return """
SELECT
  customer.id,
  customer.descriptive_name,
  customer.currency_code,
  customer.time_zone,
  customer.manager,
  customer.status
FROM customer
""".strip()


def build_campaign_daily_query(start_date: date, end_date: date) -> str:
    """Build validated GAQL query for daily campaign-level advertising metrics."""
    if start_date > end_date:
        raise ValueError("start_date must be on or before end_date")
    s_str = start_date.strftime("%Y-%m-%d")
    e_str = end_date.strftime("%Y-%m-%d")
    return f"""
SELECT
  customer.id,
  customer.descriptive_name,
  customer.currency_code,
  customer.time_zone,
  campaign.id,
  campaign.name,
  campaign.status,
  ad_group.id,
  ad_group.name,
  ad_group.status,
  segments.date,
  segments.device,
  segments.ad_network_type,
  metrics.impressions,
  metrics.clicks,
  metrics.ctr,
  metrics.average_cpc,
  metrics.cost_micros,
  metrics.conversions,
  metrics.conversions_value
FROM campaign
WHERE segments.date BETWEEN '{s_str}' AND '{e_str}'
  AND campaign.status != 'REMOVED'
  AND ad_group.status != 'REMOVED'
ORDER BY segments.date ASC
""".strip()
