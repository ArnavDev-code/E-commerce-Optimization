# FunnelLeak tracking pixel (Shopify web pixel extension)

This is the code Shopify runs on a shop's storefront. FunnelLeak AI switches it
on for each shop with one click (`POST /api/pixel/install`), passing that shop's
tracking key and the event address as settings.

## One-time release (by you, the app owner)

The extension has to be released once with the app that holds your Shopify
credentials. Shopify CLI is the only way to do that.

1. Install the CLI: `npm install -g @shopify/cli`
2. From a folder that holds your Shopify app config, link the app:
   `shopify app config link` and choose the app whose API key is in `.env`.
3. Copy `extensions/funnelleak-pixel` into that app's `extensions/` folder.
4. In that app's `shopify.app.toml` set
   `scopes = "read_products,read_orders,read_inventory,read_locations,write_pixels,read_customer_events"`.
5. Release: `shopify app deploy`.
6. Set `SHOPIFY_SCOPES` in `.env` to the same list, restart the backend, then
   disconnect and reconnect the shop in FunnelLeak so Shopify grants the new scopes.

## Per shop

Integrations → Storefront Tracking → **Turn on tracking**. Needs a public HTTPS
`PUBLIC_API_URL`, because Shopify blocks plain-HTTP requests from storefronts.

The pixel only sends events for shoppers who accepted analytics cookies.
