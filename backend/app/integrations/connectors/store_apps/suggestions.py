"""Turn store-app snapshots into suggested actions.

Fixed rules, no AI and no impact estimates: each suggestion states what was
found and what to do about it.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.connection import DataSourceConnection
from app.models.product import Product

# Klaviyo flow label -> (title, what to do)
FLOW_ADVICE = {
    "abandoned cart or checkout": (
        "Set up an abandoned cart email",
        "Create a flow that emails shoppers who leave items in their cart or checkout."),
    "welcome": (
        "Set up a welcome email",
        "Create a flow that greets new subscribers and points them to your best products."),
    "post-purchase": (
        "Set up a post-purchase email",
        "Create a flow that follows an order with care tips and a review request."),
    "browse abandonment": (
        "Set up a browse abandonment email",
        "Create a flow that reminds subscribers of products they viewed."),
    "win-back": (
        "Set up a win-back email",
        "Create a flow that contacts customers who have not ordered in a while."),
}


def build_suggestions(db: Session, store_id: uuid.UUID) -> List[Dict[str, Any]]:
    """Suggestions from every connected app, most useful first."""
    snapshots = {
        conn.provider: (conn.config_json or {}).get("snapshot") or {}
        for conn in db.execute(select(DataSourceConnection).where(
            DataSourceConnection.store_id == store_id,
            DataSourceConnection.provider.in_(("klaviyo", "judgeme", "clarity")),
            DataSourceConnection.connection_status == "connected",
        )).scalars()
    }
    titles = {str(p.id): p.title for p in db.execute(
        select(Product).where(Product.store_id == store_id)).scalars()}
    suggestions: List[Dict[str, Any]] = []

    def add(provider: str, key: str, title: str, found: str, action: str,
            products: List[str] | None = None) -> None:
        suggestions.append({
            "id": f"{provider}:{key}", "source": provider, "title": title, "found": found,
            "action": action, "products": products or [],
            "as_of": snapshots[provider].get("as_of"),
        })

    flows = snapshots.get("klaviyo", {}).get("store", {})
    for label, (title, action) in FLOW_ADVICE.items():
        if str(flows.get(f"{label} flow", "")).startswith("no live flow"):
            add("klaviyo", label, title,
                f"No live Klaviyo flow has a name matching {label}. "
                "Skip this if you already send it under another name.", action)

    rage: List[str] = []
    unreviewed: List[str] = []
    low: List[str] = []
    for product_id, values in snapshots.get("judgeme", {}).get("products", {}).items():
        if product_id not in titles:
            continue
        count = int(values.get("review_count", 0))
        if count == 0:
            unreviewed.append(titles[product_id])
        elif count >= 3 and float(values["average_rating"].split()[0]) < 4:
            low.append(f"{titles[product_id]} ({values['average_rating']}, {count} reviews)")
    if low:
        add("judgeme", "low-rating", "Fix what low reviews complain about",
            f"{len(low)} products average under 4 stars.",
            "Read their recent reviews, then correct the product page or the product itself.",
            sorted(low))
    if unreviewed:
        add("judgeme", "no-reviews", "Collect reviews for unreviewed products",
            f"{len(unreviewed)} products have no reviews.",
            "Turn on review request emails in Judge.me and import reviews you already have "
            "from real customers.", sorted(unreviewed))

    for product_id, values in snapshots.get("clarity", {}).get("products", {}).items():
        share = float(str(values.get("sessions_with_rage_clicks_pct", "0")).rstrip("%"))
        if product_id in titles and share >= 5 and int(values.get("sessions_last_3_days", 0)) >= 20:
            rage.append(f"{titles[product_id]} ({share:.0f}% of sessions)")
    if rage:
        add("clarity", "rage-clicks", "Fix elements shoppers click in frustration",
            f"{len(rage)} product pages had rage clicks in at least 5% of sessions.",
            "Watch the recordings in Clarity and repair what does not respond.", sorted(rage))

    return suggestions
