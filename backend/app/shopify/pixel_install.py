"""Install the FunnelLeak web pixel on a connected shop with one call.

The pixel code lives in ``extensions/funnelleak-pixel`` and is released once
with Shopify CLI. After that, ``webPixelCreate`` switches it on for a shop and
passes that shop's tracking key, so the merchant never pastes code.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from app.shopify.client import ShopifyApiError, ShopifyGraphQLClient

logger = logging.getLogger(__name__)

REQUIRED_SCOPES = ("write_pixels", "read_customer_events")

_CREATE = """
mutation webPixelCreate($webPixel: WebPixelInput!) {
  webPixelCreate(webPixel: $webPixel) {
    userErrors { field message code }
    webPixel { id settings }
  }
}
"""

_UPDATE = """
mutation webPixelUpdate($id: ID!, $webPixel: WebPixelInput!) {
  webPixelUpdate(id: $id, webPixel: $webPixel) {
    userErrors { field message code }
    webPixel { id settings }
  }
}
"""

_CURRENT = "query { webPixel { id settings } }"


class PixelInstallError(Exception):
    """Install failed; ``code`` is stable for the API, the message is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def missing_scopes(granted: Optional[str]) -> list[str]:
    have = {s.strip() for s in (granted or "").split(",") if s.strip()}
    return [scope for scope in REQUIRED_SCOPES if scope not in have]


def _current_pixel_id(client: ShopifyGraphQLClient) -> Optional[str]:
    try:
        pixel = client.execute(_CURRENT).get("webPixel")
    except ShopifyApiError:
        # Shopify answers with an error, not null, when this app has no pixel yet.
        return None
    return pixel.get("id") if pixel else None


def _run(client: ShopifyGraphQLClient, query: str, variables: Dict[str, Any], field: str) -> Dict[str, Any]:
    return client.execute(query, variables).get(field) or {}


def install_web_pixel(client: ShopifyGraphQLClient, settings: Dict[str, str]) -> str:
    """Create the shop's pixel, or update it if it already exists. Returns its ID."""
    pixel_id = _current_pixel_id(client)

    # Shopify's docs show settings both as a JSON string and as an object, so
    # try the string first and fall back to the object if it is rejected.
    last = "unknown error"
    for payload in (json.dumps(settings), settings):
        variables: Dict[str, Any] = {"webPixel": {"settings": payload}}
        if pixel_id:
            variables["id"] = pixel_id
            result = _run(client, _UPDATE, variables, "webPixelUpdate")
        else:
            result = _run(client, _CREATE, variables, "webPixelCreate")

        errors = result.get("userErrors") or []
        if not errors and (result.get("webPixel") or {}).get("id"):
            return result["webPixel"]["id"]
        if any(e.get("code") == "TAKEN" for e in errors) and not pixel_id:
            pixel_id = _current_pixel_id(client)
            if pixel_id:
                continue
        logger.warning("webPixel install on %s rejected: %s", client.shop_domain, errors)
        last = errors[0].get("message") if errors else "Shopify returned no pixel"
    raise PixelInstallError("rejected", f"Shopify did not accept the pixel: {last}")
