# Phase B Connector Readiness Baseline

This is the read-only audit snapshot recorded before Phase B code changes. It
describes repository evidence, not proof of access to a provider account.

## Baseline validation

- Connector-focused backend tests: **50 passed**. These tests use local database
  fixtures and mocked provider responses; they are not live-provider tests.
- No local Docker CLI is available, so PostgreSQL-backed Compose validation is
  blocked.
- Shopify app settings and the encryption key are present in the local
  environment, but their values and validity were not inspected or disclosed.
- Google OAuth, Google Ads OAuth, and Meta app settings are unset in the loaded
  local configuration. PostHog credentials are supplied per merchant in the
  Integrations UI and no merchant key was available for a live test.

## Connector-by-connector baseline

| Connector | Existing implementation | Existing automated coverage | Live authentication/data |
|---|---|---|---|
| Shopify | OAuth/HMAC/state validation, encrypted expiring offline tokens, product/order/inventory sync, webhooks, and disconnect are present. | OAuth, sync, webhooks, token refresh, duplicate webhook delivery, and tenant-isolation tests exist. | Blocked: no provider authorization or live store sync performed. |
| GA4 | OAuth, encrypted tokens, property discovery/selection, Data API reports, metrics persistence, and disconnect are present. | OAuth callback, property selection, mocked report sync, idempotency, and disconnect tests exist. | Blocked: Google OAuth credentials and a live property are unavailable. |
| PostHog | Merchant-entered Personal API Key, endpoint validation, project discovery/selection, HogQL aggregate sync, encrypted storage, and disconnect are present. | Credential validation, endpoint security, query safety, sync, rate-limit classification, tenant isolation, and uniqueness tests exist. | Blocked: no merchant API key/project was available. |
| Google Ads | OAuth, account discovery/selection, GAQL reporting, pagination/retries, normalized ad metrics, and persistence are present. | Account selection, provider-bound OAuth state, and attribution/analytics behavior are tested; the connector-focused suite passes. | Blocked: Google OAuth and an accessible Ads account are unavailable. |
| Meta Ads | OAuth, ad-account discovery/selection, paginated Insights retrieval, normalized ad metrics, and persistence are present. | Account selection and selected normalization/attribution behavior are tested; the connector-focused suite passes. | Blocked: Meta app settings and an accessible ad account are unavailable. |

## Gaps identified before implementation

- Shopify inventory synchronization reuses one cursor across locations, queries
  only the first location page, and inserts a fresh daily inventory snapshot on
  every run. Repeated syncs can therefore duplicate snapshots and pagination
  can omit levels. The Shopify page also treats any HTTP-successful sync
  response as success without checking its returned status.
- GA4 `runReport` sets a row limit but does not request subsequent pages.
  Property selection persists a client-supplied ID/name without confirming that
  the property was returned by the connected account. Invalid GA4 dates are
  silently converted to the current date. The GA4 UI does not check the
  response's `success` field before reporting that data synced.
- PostHog's project-discovery path consumes one API response page. Its
  normalizers substitute today's date when provider timestamps are invalid,
  which can misattribute malformed rows.
- Google Ads account selection is validated against discovered account metadata,
  and GAQL result pages are fetched. The current setup guide documents a
  September 2026 developer-token transition; current official Google Ads docs
  state developer tokens are sunset and no longer required, so adding a
  developer-token setting/header would be incorrect for the documented API
  model.
- Meta access tokens have an expiry but no provider refresh-token flow. The
  connector marks expired tokens and requires reauthorization; reconnect
  behavior must remain explicit rather than claiming automatic refresh.
- Frontend tests do not currently exercise the connector cards' authorization,
  account selection, sync failure, or disconnect workflows.

## Scope and evidence boundaries

The existing connector architecture, encrypted connection model, store-scoped
queries, connector registry, and analytics persistence are retained. The source
does not implement Shopify Web Pixel behavioral tracking or automatic
campaign-to-product mappings. Platform-reported ad conversions remain separate
from verified Shopify orders.
