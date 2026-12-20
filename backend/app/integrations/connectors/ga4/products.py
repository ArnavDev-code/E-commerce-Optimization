"""Per-product GA4 data, matched to the Shopify catalog."""

from __future__ import annotations

import re
import uuid
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.integrations.connectors.ga4.normalizer import parse_ga4_date
from app.models.analytics import ExternalAnalyticsMetric
from app.models.product import Product

ITEM_DIMENSIONS = [{"name": "date"}, {"name": "itemId"}, {"name": "itemName"}]
# Column on ExternalAnalyticsMetric -> GA4 item-scoped metric
ITEM_METRICS = {
    "product_views": "itemsViewed",
    "add_to_carts": "itemsAddedToCart",
    "checkouts": "itemsCheckedOut",
    "purchases": "itemsPurchased",
}


def _product_matcher(db: Session, store_id: uuid.UUID):
    """Match GA4 item IDs and names to products.

    Shopify's Google channel sends ``shopify_<country>_<productId>_<variantId>``;
    custom setups often send a product ID, variant ID or SKU. An exact, unique
    title is the last resort.
    """
    by_id: Dict[str, uuid.UUID] = {}
    by_title: Dict[str, Optional[uuid.UUID]] = {}
    for product in db.execute(select(Product).where(Product.store_id == store_id)).scalars():
        if product.shopify_product_id:
            by_id[product.shopify_product_id.rsplit("/", 1)[-1]] = product.id
        for variant in product.variants:
            if variant.shopify_variant_id:
                by_id[variant.shopify_variant_id.rsplit("/", 1)[-1]] = product.id
            if variant.sku:
                by_id[variant.sku.lower()] = product.id
        title = product.title.strip().lower()
        by_title[title] = None if title in by_title else product.id

    def match(item_id: str, item_name: str) -> Optional[uuid.UUID]:
        shopify = re.fullmatch(r"shopify_[a-z]+_(\d+)_(\d+)", item_id, re.IGNORECASE)
        candidates = shopify.groups() if shopify else (item_id.rsplit("/", 1)[-1].lower(),)
        for candidate in candidates:
            if candidate in by_id:
                return by_id[candidate]
        return by_title.get(item_name.strip().lower())

    return match


def store_item_report(
    db: Session,
    store_id: uuid.UUID,
    connection_id: uuid.UUID,
    property_id: str,
    report: Dict[str, Any],
    start: date,
    end: date,
) -> int:
    """Replace this window's GA4 product rows with the report. Does not commit."""
    names = [h.get("name") for h in report.get("metricHeaders", [])]
    match = _product_matcher(db, store_id)
    rows: Dict[Tuple[date, str], Dict[str, Any]] = {}
    for row in report.get("rows", []):
        dimensions = [d.get("value", "") for d in row.get("dimensionValues", [])]
        if len(dimensions) != len(ITEM_DIMENSIONS):
            continue  # not a product row
        day, item_id, item_name = dimensions
        values = dict(zip(names, (v.get("value") for v in row.get("metricValues", []))))
        key = (parse_ga4_date(day), item_id[:255])
        entry = rows.setdefault(key, {"product_id": None, **{column: 0 for column in ITEM_METRICS}})
        entry["product_id"] = entry["product_id"] or match(item_id, item_name)
        for column, metric in ITEM_METRICS.items():
            entry[column] += int(float(values.get(metric) or 0))

    db.execute(delete(ExternalAnalyticsMetric).where(
        ExternalAnalyticsMetric.store_id == store_id,
        ExternalAnalyticsMetric.provider == "ga4",
        ExternalAnalyticsMetric.report_date >= start,
        ExternalAnalyticsMetric.report_date <= end,
    ))
    for (day, item_id), entry in rows.items():
        db.add(ExternalAnalyticsMetric(
            store_id=store_id,
            connection_id=connection_id,
            provider="ga4",
            provider_property_id=property_id,
            report_date=day,
            dimension_type="product",
            dimension_value=item_id,
            mapping_level="product_mapped" if entry["product_id"] else "unmapped_product",
            **entry,
        ))
    return len(rows)


def resolve_window(start: str, end: str, today: date) -> Tuple[date, date]:
    """Turn GA4 date strings ("30daysAgo", "yesterday", ISO) into dates."""
    def resolve(value: str) -> date:
        if value == "today":
            return today
        if value == "yesterday":
            return date.fromordinal(today.toordinal() - 1)
        if value.endswith("daysAgo"):
            return date.fromordinal(today.toordinal() - int(value[:-7]))
        return date.fromisoformat(value)

    return resolve(start), resolve(end)
