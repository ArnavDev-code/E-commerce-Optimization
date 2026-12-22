# Shopify Integration Setup

This guide walks you through connecting FunnelLeak AI to your Shopify store. If you just want to explore the platform, skip this entirely and use **Demo Mode** (`DEMO_MODE=true`).

---

## Prerequisites

- A [Shopify Partner](https://partners.shopify.com) account (free to create)
- A development store or an existing Shopify store
- FunnelLeak AI running locally (see [Quick Start](../README.md#quick-start))

---

## Step 1: Create a Shopify Partner Account

1. Go to [https://partners.shopify.com](https://partners.shopify.com)
2. Click **Join now** and complete registration
3. Once logged in, you'll land on the Partner Dashboard

> **Already have a Partner account?** Skip to Step 2.

---

## Step 2: Create a New App

1. In the Partner Dashboard, navigate to **Apps** in the left sidebar
2. Click **Create app**
3. Select **Create app manually**
4. Enter the app name: `FunnelLeak AI` (or any name you prefer)
5. Set the **App URL** to your API's install entry:
   ```
   https://<your-domain>/api/shopify/install
   ```
   Shopify opens this when a merchant installs or launches the app. It verifies
   Shopify's signature and sends the merchant to FunnelLeak's sign-in, then
   straight into the Shopify authorization for that shop. (Locally, use
   `http://localhost:8000/api/shopify/install`.)
6. Set **Allowed redirection URL(s)**:
   ```
   http://localhost:8000/api/shopify/oauth/callback
   ```
7. Under **Compliance webhooks** (required before an App Store listing), set:
   | Topic | URL |
   |---|---|
   | Customer data request | `https://<your-domain>/api/shopify/compliance/customers/data_request` |
   | Customer data erasure | `https://<your-domain>/api/shopify/compliance/customers/redact` |
   | Shop data erasure | `https://<your-domain>/api/shopify/compliance/shop/redact` |

   FunnelLeak stores no customer personal data, so the two customer callbacks
   only verify the signature and acknowledge. The shop callback (sent about 48
   hours after an uninstall) erases the store and everything imported for it.
8. Click **Create app**

---

## Step 3: Get Your API Credentials

1. After creating the app, go to **App setup** → **Client credentials**
2. Copy the **API key** (also called Client ID)
3. Copy the **API secret key** (also called Client Secret)

> ⚠️ **Never commit these values to version control.** Store them in your `.env` file only.

---

## Step 4: Configure Required Scopes

FunnelLeak AI requests the following OAuth scopes:

| Scope               | Why It's Needed                                                        |
| -------------------- | ---------------------------------------------------------------------- |
| `read_products`      | Fetch product catalog, variants, pricing, images, and inventory status |
| `read_orders`        | Analyze order history to calculate conversion rates and revenue        |
| `read_inventory`     | Read inventory item quantities at each location                        |
| `read_locations`     | Read location records used to group inventory quantities                |
| `write_pixels`       | Switch on the FunnelLeak tracking pixel for the shop (one click)        |
| `read_customer_events` | Required by Shopify alongside `write_pixels` for web pixels          |

The product, order and inventory scopes are **read-only**; FunnelLeak AI never modifies that data. `write_pixels` only lets FunnelLeak switch on its own tracking pixel. See `extensions/funnelleak-pixel/README.md` for the one-time release of that pixel.

The order sync requests only non-identifying order and line-item fields, but Shopify classifies order data as protected customer data. For a development-store app, request **Customer data** (Level 1) under the app's **Settings → Access requests → Protected customer data** and complete the data-protection details. FunnelLeak does not request customer names, email, phone, or address fields. The default sync covers the latest 60 days; `read_all_orders` is only needed if you later request older order history and Shopify grants that access.

---

## Step 5: Set Environment Variables

Add the following to your `.env` file (copy from `.env.example` if you haven't already):

```env
SHOPIFY_API_KEY=your_api_key_here
SHOPIFY_API_SECRET=your_api_secret_key_here
SHOPIFY_SCOPES=read_products,read_orders,read_inventory,read_locations,write_pixels,read_customer_events
SHOPIFY_API_VERSION=2026-10
SHOPIFY_REDIRECT_URI=http://localhost:8000/api/shopify/oauth/callback
```

Make sure `DEMO_MODE` is set to `false` (or removed) if you want to use live Shopify data:

```env
DEMO_MODE=false
```

---

## Step 6: Test the OAuth Flow

1. Start FunnelLeak AI:
   ```bash
   docker compose up --build
   ```

2. Log in to FunnelLeak AI and open **Integrations**.
3. Enter your `your-store.myshopify.com` domain and start the Shopify OAuth flow.
4. Approve the requested permissions. Shopify returns to
   `/api/shopify/oauth/callback`; the backend exchanges the code and stores the
   expiring offline access and refresh tokens encrypted at rest.
5. Check the Shopify status in Integrations or call the authenticated
   `GET /api/shopify/status` endpoint.

---

## Step 7: Trigger Initial Data Sync

Once connected, trigger the first data sync:

```bash
curl -X POST http://localhost:8000/api/shopify/sync \
  -H "Authorization: Bearer <merchant-access-token>"
```

This pulls your product catalog and recent order history. Depending on your store size, the initial sync may take a few minutes.

---

## Troubleshooting

### "Invalid API key" error
- Double-check that `SHOPIFY_API_KEY` matches the **API key** (not the API secret) from your Partner Dashboard
- Ensure there are no leading/trailing spaces in the `.env` value

### OAuth redirect fails
- Confirm your **Allowed redirection URL** in Shopify matches exactly:
  `http://localhost:8000/api/shopify/oauth/callback`
- If running behind a reverse proxy, update both the Shopify app config and `SHOPIFY_APP_URL` env var

### "Shop not found" error
- Use the full myshopify.com domain: `your-store.myshopify.com` (not a custom domain)

### Sync stuck or incomplete
- Check backend logs: `docker compose logs backend`
- Large stores (10k+ products) may take several minutes on first sync
- Subsequent syncs are incremental and much faster

---

## API Version

FunnelLeak AI uses Shopify API version **2026-10**. This is configured via the `SHOPIFY_API_VERSION` environment variable. When a newer stable API version is released, update this value and test for any breaking changes.

---

## Security Notes

- Access and refresh tokens are **encrypted at rest** using the `ENCRYPTION_KEY` from your `.env`
- Expiring offline tokens are refreshed automatically before they expire; if the 90-day refresh token expires, reconnect the store
- Tokens are never logged or exposed in API responses
- All Shopify API calls use HTTPS
- FunnelLeak AI requests **read-only** scopes exclusively
