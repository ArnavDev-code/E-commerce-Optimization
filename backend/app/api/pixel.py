"""First-party storefront tracking: public event intake and the pixel snippet.

The snippet is pasted into Shopify Admin as a custom pixel. It posts to
``/api/pixel/events`` without a login, so each request carries a signed
per-store key. The key is visible to anyone who inspects the storefront: it
says which store an event belongs to, it does not prove the event is genuine.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional
from urllib.parse import parse_qs, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import get_current_store
from app.config import get_settings
from app.database import get_db
from app.models.event import StorefrontEvent
from app.models.store import ConnectedStore
from app.shopify.client import ShopifyApiError
from app.shopify.pixel_install import PixelInstallError, install_web_pixel, missing_scopes
from app.shopify.tokens import create_store_graphql_client

router = APIRouter(prefix="/pixel", tags=["Storefront Tracking"])

EVENT_TYPES = {
    "page_viewed",
    "product_viewed",
    "product_added_to_cart",
    "checkout_started",
    "checkout_completed",
}
# Extra products in one checkout are stored under "<type>_item" so product
# metrics can count them without inflating store-wide checkout totals.
MULTI_PRODUCT_TYPES = {"checkout_started", "checkout_completed"}
MAX_BODY_BYTES = 16_000
MAX_PRODUCTS = 50


class PixelEvent(BaseModel):
    key: str = Field(max_length=200)
    event_id: str = Field(min_length=1, max_length=100)
    event_type: str = Field(max_length=100)
    client_id: str = Field(min_length=1, max_length=200)
    timestamp: datetime
    product_ids: List[str] = Field(default_factory=list, max_length=MAX_PRODUCTS)
    page_url: Optional[str] = Field(default=None, max_length=4000)
    referrer: Optional[str] = Field(default=None, max_length=4000)
    utm_source: Optional[str] = Field(default=None, max_length=200)
    user_agent: Optional[str] = Field(default=None, max_length=1000)


def _signature(store_id: uuid.UUID) -> str:
    secret = get_settings().SECRET_KEY.encode()
    return hmac.new(secret, f"pixel:{store_id.hex}".encode(), hashlib.sha256).hexdigest()[:32]


def make_pixel_key(store_id: uuid.UUID) -> str:
    return f"{store_id.hex}.{_signature(store_id)}"


def _store_id_from_key(key: str) -> Optional[uuid.UUID]:
    raw_id, _, signature = key.partition(".")
    try:
        store_id = uuid.UUID(hex=raw_id)
    except ValueError:
        return None
    return store_id if hmac.compare_digest(signature.encode(), _signature(store_id).encode()) else None


def _product_gid(value: str) -> Optional[str]:
    number = value.rsplit("/", 1)[-1]
    return f"gid://shopify/Product/{number}" if number.isdigit() else None


def _device(user_agent: Optional[str]) -> str:
    ua = (user_agent or "").lower()
    if not ua:
        return "unknown"
    if "ipad" in ua or "tablet" in ua or ("android" in ua and "mobile" not in ua):
        return "tablet"
    return "mobile" if "mobi" in ua or "iphone" in ua else "desktop"


def _traffic_source(event: PixelEvent) -> str:
    if event.utm_source:
        return event.utm_source.strip().lower()[:255]
    host = urlsplit(event.referrer or "").hostname
    own = urlsplit(event.page_url or "").hostname
    if not host or host == own:
        return "direct"
    return host.removeprefix("www.")[:255]


def _clean_url(url: Optional[str]) -> Optional[str]:
    """Drop query strings and fragments, which can carry personal data."""
    if not url:
        return None
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))[:1000]


@router.post("/events", status_code=status.HTTP_202_ACCEPTED)
async def ingest_event(request: Request, db: Session = Depends(get_db)) -> dict[str, int]:
    """Accept one storefront event.

    The body is JSON sent as ``text/plain`` so the sandboxed pixel can post it
    without a CORS preflight.
    """
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Event is too large")
    try:
        event = PixelEvent.model_validate(json.loads(body))
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="Invalid event")

    store_id = _store_id_from_key(event.key)
    store = db.get(ConnectedStore, store_id) if store_id else None
    if not store or not store.is_active:
        raise HTTPException(status_code=401, detail="Unknown tracking key")
    if event.event_type not in EVENT_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported event type")

    now = datetime.now(timezone.utc)
    occurred = event.timestamp
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=timezone.utc)
    occurred = occurred.astimezone(timezone.utc)
    if not now - timedelta(days=1) <= occurred <= now + timedelta(minutes=5):
        raise HTTPException(status_code=400, detail="Event time is out of range")

    # One visitor per day stands in for a session; the raw client ID is not kept.
    session_id = hashlib.sha256(
        f"{store.id.hex}:{event.client_id}:{occurred.date()}".encode()
    ).hexdigest()

    duplicate = db.execute(
        select(StorefrontEvent.id).where(
            StorefrontEvent.store_id == store.id,
            StorefrontEvent.event_type == event.event_type,
            StorefrontEvent.event_timestamp == occurred,
            StorefrontEvent.session_id == session_id,
        ).limit(1)
    ).first()
    if duplicate:
        return {"stored": 0}

    products: List[Optional[str]] = list(
        dict.fromkeys(gid for gid in map(_product_gid, event.product_ids) if gid)
    ) or [None]
    if event.event_type not in MULTI_PRODUCT_TYPES:
        products = products[:1]

    for index, product_gid in enumerate(products):
        db.add(
            StorefrontEvent(
                store_id=store.id,
                event_type=event.event_type if index == 0 else f"{event.event_type}_item",
                session_id=session_id,
                shopify_product_id=product_gid,
                page_url=_clean_url(event.page_url),
                device_category=_device(event.user_agent),
                traffic_source=_traffic_source(event),
                event_data={"event_id": event.event_id},
                event_timestamp=occurred,
            )
        )
    db.commit()
    return {"stored": len(products)}


_SNIPPET = """// FunnelLeak AI storefront tracking.
// Shopify Admin > Settings > Customer events > Add custom pixel.
// Customer privacy: require "Analytics" permission.
const ENDPOINT = __ENDPOINT__;
const KEY = __KEY__;

async function utmSource(url) {
  const match = /[?&]utm_source=([^&#]+)/.exec(url || "");
  if (match) {
    const value = decodeURIComponent(match[1]);
    await browser.sessionStorage.setItem("fl_utm", value);
    return value;
  }
  return (await browser.sessionStorage.getItem("fl_utm")) || null;
}

async function send(event, productIds) {
  const page = event.context.document;
  const url = page.location.href;
  fetch(ENDPOINT, {
    method: "POST",
    keepalive: true,
    headers: { "Content-Type": "text/plain" },
    body: JSON.stringify({
      key: KEY,
      event_id: event.id,
      event_type: event.name,
      client_id: event.clientId,
      timestamp: event.timestamp,
      product_ids: productIds.filter(Boolean).map(String).slice(0, 50),
      page_url: url,
      referrer: page.referrer || null,
      utm_source: await utmSource(url),
      user_agent: event.context.navigator.userAgent,
    }),
  }).catch(() => {});
}

analytics.subscribe("page_viewed", (e) => send(e, []));
analytics.subscribe("product_viewed", (e) => send(e, [e.data.productVariant?.product?.id]));
analytics.subscribe("product_added_to_cart", (e) =>
  send(e, [e.data.cartLine?.merchandise?.product?.id]));
for (const name of ["checkout_started", "checkout_completed"]) {
  analytics.subscribe(name, (e) =>
    send(e, (e.data.checkout?.lineItems || []).map((line) => line.variant?.product?.id)));
}
"""


def _publicly_reachable(base: str) -> bool:
    return base.startswith("https://") and urlsplit(base).hostname not in ("localhost", "127.0.0.1")


@router.post("/install")
def install_pixel(
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Switch the FunnelLeak pixel on for this shop. No code to paste."""
    base = get_settings().PUBLIC_API_URL.rstrip("/")
    if not _publicly_reachable(base):
        raise HTTPException(
            status_code=400,
            detail="Tracking needs a public HTTPS address. Set PUBLIC_API_URL first.",
        )
    if not store.access_token_encrypted:
        raise HTTPException(status_code=400, detail="Connect Shopify first.")
    missing = missing_scopes(store.scopes)
    if missing:
        raise HTTPException(
            status_code=409,
            detail=f"Reconnect Shopify to grant: {', '.join(missing)}.",
        )
    try:
        pixel_id = install_web_pixel(
            create_store_graphql_client(db, store),
            {"key": make_pixel_key(store.id), "endpoint": f"{base}/api/pixel/events"},
        )
    except PixelInstallError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except ShopifyApiError as exc:
        raise HTTPException(status_code=502, detail=f"Shopify error: {exc}")
    return {"status": "installed", "pixel_id": pixel_id}


@router.get("/config")
def pixel_config(
    store: ConnectedStore = Depends(get_current_store),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the snippet for this store and whether events are arriving."""
    base = get_settings().PUBLIC_API_URL.rstrip("/")
    endpoint = f"{base}/api/pixel/events"
    count, last = db.execute(
        select(func.count(StorefrontEvent.id), func.max(StorefrontEvent.received_at)).where(
            StorefrontEvent.store_id == store.id,
            StorefrontEvent.received_at >= datetime.now(timezone.utc) - timedelta(days=1),
        )
    ).one()
    missing = missing_scopes(store.scopes)
    return {
        "shop_domain": store.shop_domain,
        "endpoint": endpoint,
        "publicly_reachable": _publicly_reachable(base),
        "can_install": bool(store.access_token_encrypted) and not missing,
        "missing_scopes": missing,
        "events_last_24h": count,
        "last_received_at": last,
        "snippet": _SNIPPET.replace("__ENDPOINT__", json.dumps(endpoint)).replace(
            "__KEY__", json.dumps(make_pixel_key(store.id))
        ),
    }
