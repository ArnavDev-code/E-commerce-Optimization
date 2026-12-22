# API Reference

Base URL: `http://localhost:8000/api`

The backend exposes interactive OpenAPI documentation at `/docs` and `/redoc`.
Unless noted as an OAuth callback, webhook, or health check, endpoints require
`Authorization: Bearer <access-token>` and operate on the authenticated
merchant's active store. Request and response models in OpenAPI are the
authoritative schema.

## System and authentication

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Database-backed liveness/readiness check |
| `POST` | `/auth/register` | Register a merchant |
| `POST` | `/auth/login` | Authenticate a merchant |
| `POST` | `/auth/demo` | Start a demo session |
| `GET` | `/auth/me` | Read the authenticated merchant profile |
| `GET` | `/auth/options` | Public: whether this server can send email (`email_enabled`) |
| `POST` | `/auth/forgot-password` | Email a one-hour reset link (same answer for unknown emails; `503` if email is not set up) |
| `POST` | `/auth/reset-password` | Set a new password with an emailed token (single use) |
| `POST` | `/auth/verify-email` | Confirm an email address with an emailed token |
| `POST` | `/auth/resend-verification` | Send a fresh confirmation email |

Passwords are at least 8 characters. Reset and confirmation tokens are random,
single use, stored only as hashes, and expire after 1 hour and 24 hours.

## Account settings

| Method | Endpoint | Purpose |
|---|---|---|
| `PATCH` | `/account/profile` | Change the display name |
| `POST` | `/account/change-password` | Change password (needs the current one) |
| `GET` | `/account/export` | Download a JSON copy of the account and imported data (no credentials) |
| `POST` | `/account/delete` | Permanently erase the account and all store data (needs password and email) |

The shared demo account is read-only for these endpoints.

`GET /health` runs a lightweight database query. It returns `200` with
`status: "healthy"` and `database: "connected"` when the database is reachable,
or `503` with an unhealthy status when the query fails. It does not expose
configuration values or credentials.

## Analytics and catalog

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/analytics/dashboard` | Dashboard summary |
| `GET` | `/analytics/overview` | Store analytics overview |
| `GET` | `/analytics/funnel` | Funnel metrics |
| `GET` | `/analytics/ads` | Aggregated Google Ads and Meta Ads reporting |
| `GET` | `/products` | List store products and metrics |
| `GET` | `/products/{product_id}` | Get a product |
| `PUT` | `/products/{product_id}/cost` | Set a product's unit cost |
| `POST` | `/products/costs/bulk` | Update product costs in bulk |

Shopify is authoritative for orders and revenue. Advertising-platform
conversions and conversion value remain separate, platform-attributed metrics;
they are not verified Shopify purchases.

## Leaks and recommendations

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/leaks` | List detected leaks |
| `GET` | `/leaks/{leak_id}` | Get a leak |
| `POST` | `/leaks/detect` | Run leak detection for a date window |
| `POST` | `/leaks/{leak_id}/diagnose` | Generate a diagnosis |
| `GET` | `/leaks/{leak_id}/diagnosis` | Read the latest diagnosis |
| `GET` | `/recommendations/consent` | Read Gemini data-processing consent |
| `PUT` | `/recommendations/consent` | Update Gemini data-processing consent |
| `GET` | `/recommendations/evaluation-status` | Read the last evaluation result |
| `GET` | `/recommendations` | List prioritized recommendations |
| `GET` | `/recommendations/{rec_id}` | Get a recommendation |
| `POST` | `/recommendations/generate` | Evaluate recent data and generate recommendations |
| `PATCH` | `/recommendations/{rec_id}/status` | Update status and optional merchant notes |
| `GET` | `/experiments` | List experiments and recorded results |
| `POST` | `/experiments` | Start an experiment from an accepted recommendation |
| `PATCH` | `/experiments/{experiment_id}` | Complete or cancel an experiment |
| `POST` | `/experiments/{experiment_id}/results` | Record measured control/treatment values |

Gemini is optional. When provider credentials/model or merchant consent are
missing, generation uses the deterministic fallback. Only aggregated evidence
is eligible for Gemini; generation is not triggered by dashboard loads. Consent
is stored against the authenticated merchant and defaults to disabled. The
consent response exposes only a boolean `gemini_enabled` status, never a key.
The evaluation-status response is `not_run`, `insufficient_data`, `no_leaks`,
`no_recommendations`, or `recommendations_available`. Regeneration evaluates
the recent 30-day window by default (`days` may be set from 7 to 90), then
generates from detected leaks. Repeat evaluations update matching leak records
instead of creating duplicates.
The evaluation uses product-level storefront events plus store-level GA4 and
PostHog funnel aggregates where available. Device conversion-gap findings
require at least 100 views in both mobile and desktop segments and are marked
directional rather than statistically significant. Advertising trend findings
require aligned provider attribution windows, currencies, sufficient clicks,
increased spend, and declining platform-reported conversions; they never imply
verified Shopify orders or campaign-to-product mappings.

Recommendation statuses include `new`, `accepted`, `rejected`, `in_progress`,
`experiment_running`, `implemented`, `completed`, and `archived`. An experiment
created from a recommendation is store-scoped and starts as running. Before/after
comparisons are not randomized A/B tests. Recorded results include absolute and
relative changes; relative change is unavailable when the control value is zero,
and statistical significance is not inferred by this workflow.

## Shopify

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/shopify/oauth/authorize` | Start store authorization |
| `GET` | `/shopify/oauth/callback` | Verify OAuth callback and complete authorization |
| `GET` | `/shopify/status` | Read active store and recent sync status |
| `POST` | `/shopify/sync` | Run a store sync |
| `POST` | `/shopify/disconnect` | Revoke local connection state |
| `POST` | `/shopify/webhooks` | Receive signed Shopify webhooks |
| `POST` | `/shopify/compliance/customers/data_request` | Shopify privacy compliance callback |
| `POST` | `/shopify/compliance/customers/redact` | Shopify privacy compliance callback |
| `POST` | `/shopify/compliance/shop/redact` | Shopify privacy compliance callback |

OAuth callback and webhook routes verify Shopify signatures. Initial catalog and
order synchronization is scheduled after successful authorization.

## GA4

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/integrations/ga4/connect` | Get Google OAuth URL |
| `GET` | `/integrations/ga4/callback` | Complete Google OAuth |
| `GET` | `/integrations/ga4/status` | Read connection status |
| `GET` | `/integrations/ga4/properties` | Discover accounts and properties |
| `POST` | `/integrations/ga4/select-property` | Select a GA4 property |
| `POST` | `/integrations/ga4/sync` | Sync GA4 reporting |
| `POST` | `/integrations/ga4/disconnect` | Revoke and clear the connection |

The connector requests read-only Analytics access.
GA4 sync accepts `{ "days": 30 }` for a recent range or both
`start_date` and `end_date` (`YYYY-MM-DD`) for a historical range. Set
`incremental: true` instead to refresh the connector's incremental lookback;
custom dates cannot be combined with incremental sync.

## PostHog

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/integrations/providers` | List providers and sanitized connection status |
| `POST` | `/integrations/posthog/connect` | Validate and save a Personal API Key |
| `GET` | `/integrations/posthog/status` | Read connection status |
| `GET` | `/integrations/posthog/projects` | Discover accessible projects |
| `POST` | `/integrations/posthog/project` | Select a project and optional event mappings |
| `POST` | `/integrations/posthog/sync` | Sync aggregated project metrics |
| `POST` | `/integrations/posthog/disconnect` | Clear the PostHog connection |

PostHog credentials are submitted to the authenticated backend and encrypted at
rest; do not send them to the frontend build configuration.
PostHog sync accepts the same `days`, custom `start_date`/`end_date`, and
`incremental` request fields as GA4.

## Mixpanel

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/integrations/mixpanel/connect` | Validate a read-only Service Account against a project and save it encrypted |
| `GET` | `/integrations/mixpanel/status` | Read connection status and the funnel stages found |
| `POST` | `/integrations/mixpanel/sync` | Sync daily funnel event counts (overall and by `utm_source`) |
| `POST` | `/integrations/mixpanel/disconnect` | Clear the Mixpanel connection |

`connect` takes `service_account_username`, `service_account_secret`,
`project_id` (digits), `region` (`us`, `eu` or `in`), and optionally
`project_name` and `event_mapping` (`{stage: event name}`). The region picks
one of Mixpanel's fixed hosts; free-text URLs are never accepted. The secret is
encrypted at rest and never returned.

Sync accepts `days` (1-90), custom `start_date`/`end_date` (at most 90 days) and
`incremental`. It reads the project's event names, maps the common ones
(`Product Viewed`, `Product Added`, `Checkout Started`, `Order Completed`,
`$mp_web_page_view` and similar) to funnel stages, and stores per-day counts.
Stages with no matching event stay unavailable rather than zero, and sessions
are not reported because Mixpanel event counts do not include them. Mixpanel's
Query API allows about 60 queries an hour; one sync uses roughly two per tracked
event plus one.

## Google Ads

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/integrations/google-ads/connect` | Get OAuth URL |
| `GET` | `/integrations/google-ads/callback` | Complete OAuth |
| `GET` | `/integrations/google-ads/status` | Read connection/sync status |
| `GET` | `/integrations/google-ads/accounts` | Discover accessible customer accounts |
| `POST` | `/integrations/google-ads/select-account` | Select a customer account |
| `POST` | `/integrations/google-ads/sync` | Sync daily campaign reports |
| `POST` | `/integrations/google-ads/disconnect` | Clear the connection |

Google Ads sync accepts `days` or a custom `start_date`/`end_date` date range;
`incremental: true` cannot be combined with custom dates. Metrics include
campaign and ad-group dimensions. Account discovery checks whether an
accessible account is a manager before querying its `customer_client` hierarchy;
the endpoint returns partial results with `warnings` when individual roots
cannot be queried. The REST search request uses Google's fixed page size and
follows `nextPageToken`; it does not send an unsupported `pageSize` field.

## Meta Ads

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/integrations/meta-ads/connect` | Get OAuth URL |
| `GET` | `/integrations/meta-ads/callback` | Complete OAuth |
| `GET` | `/integrations/meta-ads/status` | Read connection/sync status |
| `GET` | `/integrations/meta-ads/accounts` | Discover accessible ad accounts |
| `POST` | `/integrations/meta-ads/select-account` | Select an ad account |
| `POST` | `/integrations/meta-ads/sync` | Sync daily campaign Insights |
| `POST` | `/integrations/meta-ads/disconnect` | Clear the connection |

Meta Ads sync accepts `days` or a custom `start_date`/`end_date` date range;
`incremental: true` cannot be combined with custom dates. Reporting persists
campaign- and ad-level Insights.

Both advertising integrations are read-only. Their sync responses and
persisted reporting must not be used as proof of Shopify purchases.

## Errors and provider readiness

Validation errors use `422`; authentication errors use `401`; missing
store-scoped resources use `404`; external-provider and rate-limit errors may
use `4xx`/`5xx` responses or an explicit unsuccessful sync response. Check
connection status and latest sync error before retrying.

The route list describes implemented code, not verified provider access. See
the [integration readiness matrix](integration-readiness.md) for credentials,
permissions, persistence, error handling, and current live-validation status.
