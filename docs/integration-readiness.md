# Integration Readiness Matrix

This document describes the implemented connector paths and the evidence needed
to validate them. Connector code and mocked tests do not establish that a real
provider account can authorize or sync. No live provider account is treated as
validated by this repository review.

All integration endpoints are under `http://localhost:8000/api`. Protected
endpoints require the merchant's bearer token and operate on the active store.
OAuth secrets and provider tokens must remain backend-only; saved tokens are
encrypted with `ENCRYPTION_KEY`.

## Status summary

| Connector | Code path | Local credentials | Live provider validation |
|---|---|---|---|
| Shopify | OAuth, sync, webhooks, token refresh | Shopify app values are present in the local environment; validity is unverified | Not verified |
| GA4 | OAuth, property discovery, reporting sync | Google OAuth values are unset locally | Not verified |
| PostHog | Personal API key, project discovery, event query/sync | Entered by a merchant in the Integrations UI; not stored in `.env` | Not verified |
| Mixpanel | Service Account, project check, per-day funnel event counts via the Query API | Entered by a merchant in the Integrations UI; not stored in `.env` | Not verified (tested only against mocked responses) |
| Google Ads | OAuth, customer discovery, campaign reporting | Google Ads-specific OAuth values are unset; GA4 Google OAuth values are also unset | Not verified |
| Meta Ads | OAuth, ad-account discovery, Insights sync | Meta app values are unset locally | Not verified |

These are configuration-presence checks only. They do not reveal credential
values or prove that any credential is valid. Gemini is an optional AI provider,
not one of the five data connectors; its deterministic fallback remains
available when Gemini credentials, model, or merchant consent are absent.

## Phase B implementation and verification

The existing connector architecture was retained. The complete backend suite
passes (97 tests), and the frontend integration/dashboard tests pass (6 tests).
The frontend TypeScript production build succeeds. ESLint exits successfully
with 42 existing warnings (primarily explicit `any` and a Fast Refresh warning).
Migration 010 was upgraded and downgraded against a temporary SQLite database,
including duplicate cleanup, NULL-location normalization, uniqueness, and
rollback checks. Docker/PostgreSQL deployment validation was unavailable
because the Docker CLI is not installed here. These are local automated tests
using controlled test responses; they are not evidence of live provider access.

| Connector | Implemented | Focused automated tests | Live authenticated | Live synced | End-to-end verified |
|---|---|---|---|---|---|
| Shopify | Yes | Pass | Blocked: no live validation performed | Blocked: no live validation performed | Blocked |
| GA4 | Yes | Pass | Blocked: Google OAuth credentials unavailable | Blocked | Blocked |
| PostHog | Yes | Pass | Blocked: no merchant API key supplied | Blocked | Blocked |
| Google Ads | Yes | Pass | Blocked: Ads OAuth credentials unavailable | Blocked | Blocked |
| Meta Ads | Yes | Pass | Blocked: Meta app credentials unavailable | Blocked | Blocked |

Phase B changes retained the existing OAuth/API-key flows and storage models.
Shopify nested GraphQL connections now paginate independently; inventory
quantities aggregate across locations and daily variant/location snapshots are
idempotent. GA4 account/report results paginate, historical date ranges are
accepted, and property selection is validated against discovered access.
PostHog project discovery paginates only on the configured host, verifies
query access at project selection, and accepts historical date ranges.
Google Ads pagination follows GAQL page tokens and reporting includes ad-group
dimensions; Meta Ads pagination fails explicitly at its safety cap and sync
persists campaign- and ad-level Insights without double-counting campaign
totals in analytics. The three historical sync endpoints reject partial or
reversed custom date ranges and reject custom ranges combined with incremental
sync. Ads OAuth expiry is exposed as reconnect-required; Meta does not claim
automatic token refresh.

## Shopify

- **Credentials and setup:** `SHOPIFY_API_KEY`, `SHOPIFY_API_SECRET`,
  `SHOPIFY_SCOPES`, `SHOPIFY_API_VERSION`, and `SHOPIFY_REDIRECT_URI`. Register
  the callback URL shown by the configured redirect URI in the Shopify app.
- **Permissions:** Read-only product, order, inventory, and location scopes.
  Shopify protected-customer-data approval may be required for order access;
  the app does not request customer-identifying fields.
- **Authorization/account selection:** An authenticated merchant submits a
  `myshopify.com` domain to authorize; the store is selected in the callback
  and associated with the merchant.
- **Endpoints:** `POST /api/shopify/oauth/authorize`,
  `GET /api/shopify/oauth/callback`, `GET /api/shopify/status`,
  `POST /api/shopify/sync`, and `POST /api/shopify/disconnect`.
  The callback schedules initial sync and webhook registration. The webhook
  receiver is `POST /api/shopify/webhooks`; Shopify compliance callbacks are
  under `/api/shopify/compliance/`.
- **Persistence:** Store credentials and expiry metadata are stored on
  `ConnectedStore`; catalog, order, inventory, and sync records use the existing
  Shopify/domain models. Access and refresh tokens are encrypted at rest.
- **Errors:** Invalid shop and state inputs return client errors; OAuth/webhook
  signatures are verified; Shopify token/sync failures are surfaced through
  callback errors, API errors, sync status, and logs that must not contain
  credential values.
- **Validation:** OAuth, sync, webhook, and token-refresh tests are present.
  Focused Shopify sync tests passed, including independent location/level
  pagination and repeated-sync snapshot idempotency. No live Shopify
  authorization or store sync was performed in this review.

## Google Analytics 4 (GA4)

- **Credentials and setup:** `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
  `GOOGLE_REDIRECT_URI`, and `GOOGLE_OAUTH_SCOPES`. Enable the Google Analytics
  Admin API and Data API in the Cloud project. The active connector uses OAuth;
  it does not use a service-account credentials file or a statically configured
  property ID.
- **Permissions:** `https://www.googleapis.com/auth/analytics.readonly`.
- **Authorization/account selection:** The merchant authorizes a Google
  account, discovers its GA4 accounts/properties, then selects the property.
- **Endpoints:** `GET /api/integrations/ga4/connect`,
  `GET /api/integrations/ga4/callback`,
  `GET /api/integrations/ga4/status`,
  `GET /api/integrations/ga4/properties`,
  `POST /api/integrations/ga4/select-property`,
  `POST /api/integrations/ga4/sync`, and
  `POST /api/integrations/ga4/disconnect`.
- **Persistence:** OAuth credentials are encrypted in `DataSourceConnection`;
  reporting metrics and sync metadata are stored in the GA4 metric and sync
  tables.
- **Errors:** OAuth failures redirect to the Integrations page with an error;
  connector status tracks validation, expiry, and sync errors. Property
  discovery and sync errors are returned by the API.
- **Validation:** Focused connector/OAuth tests passed, including property
  access validation, report pagination, historical dates, and token refresh.
  Local Google OAuth credentials are unset and no live property discovery or
  report sync was performed.

## PostHog

- **Credentials and setup:** A PostHog Personal API Key and the PostHog Cloud or
  self-hosted base URL are entered in the authenticated Integrations UI. No
  PostHog environment variable is used by the active connector.
- **Permissions:** The API key must be able to read projects and run queries
  (`project:read` and `query:read`).
- **Authorization/account selection:** This is API-key authentication, not an
  OAuth flow. The merchant connects the key, discovers projects, selects one,
  and may configure event/property mappings.
- **Endpoints:** `POST /api/integrations/posthog/connect`,
  `GET /api/integrations/posthog/status`,
  `GET /api/integrations/posthog/projects`,
  `POST /api/integrations/posthog/project`,
  `POST /api/integrations/posthog/sync`,
  `POST /api/integrations/posthog/disconnect`, and
  `GET /api/integrations/providers`.
- **Persistence:** The API key is encrypted in `DataSourceConnection`;
  normalized aggregates and sync logs are stored in the external analytics
  metric and sync tables.
- **Errors:** Validation distinguishes authentication, permission, rate-limit,
  and client errors. Sync status retains the latest error without returning the
  API key.
- **Validation:** Focused tests passed for key validation, same-host project
  pagination, query access checks, timestamp normalization, and sync behavior.
  No live PostHog key or project was validated in this review.

## Google Ads

- **Credentials and setup:** `GOOGLE_ADS_CLIENT_ID`,
  `GOOGLE_ADS_CLIENT_SECRET`, `GOOGLE_ADS_REDIRECT_URI`,
  `GOOGLE_ADS_OAUTH_SCOPES`, `GOOGLE_ADS_API_VERSION` (default `v26`), and
  optional `GOOGLE_ADS_DEVELOPER_TOKEN`. Ads credentials may fall back to
  `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`, but the Ads callback URI must
  also be registered. Google documents developer tokens as sunset and ignored
  by current servers; project access is controlled through Google Cloud.
  Enable the Google Ads API and obtain the access level required for the
  intended test or production account.
- **Permissions:** `https://www.googleapis.com/auth/adwords`; the connector is
  read-only and does not request campaign-management permissions.
- **Authorization/account selection:** The merchant authorizes Google, lists
  accessible customer accounts (including manager-account relationships), and
  selects a customer before syncing. Discovery checks `customer.manager` before
  querying `customer_client`, which is available only on manager accounts.
- **Endpoints:** `GET /api/integrations/google-ads/connect`,
  `GET /api/integrations/google-ads/callback`,
  `GET /api/integrations/google-ads/status`,
  `GET /api/integrations/google-ads/accounts`,
  `POST /api/integrations/google-ads/select-account`,
  `POST /api/integrations/google-ads/sync`, and
  `POST /api/integrations/google-ads/disconnect`.
- **Persistence:** OAuth tokens and selected customer metadata are stored in
  `DataSourceConnection`; daily campaign metrics and sync logs are persisted
  separately from Shopify orders/revenue.
- **Errors:** Account discovery preserves full GoogleAdsFailure error details,
  skips inaccessible/closed customers, returns partial results with warnings,
  and surfaces an error if no usable account is discovered. Sync returns an
  explicit unsuccessful result and records connection/sync errors.
- **Validation:** Focused tests passed for OAuth token persistence, GAQL page
  tokens, account selection, ad-group normalization, and reporting behavior.
  The user reports that Google Ads OAuth succeeds; live customer discovery and
  sync were not performed during this code change.

## Meta Ads

- **Credentials and setup:** `META_APP_ID`, `META_APP_SECRET`,
  `META_REDIRECT_URI`, and `META_API_VERSION`. Register the configured callback
  URI in the Meta app and ensure the app mode/access tier permits the intended
  test account.
- **Permissions:** `ads_read` only. External merchant access may require Meta
  business verification, app review, and Marketing API approval.
- **Authorization/account selection:** The merchant authorizes the Meta app,
  lists accessible ad accounts, and selects one before syncing.
- **Endpoints:** `GET /api/integrations/meta-ads/connect`,
  `GET /api/integrations/meta-ads/callback`,
  `GET /api/integrations/meta-ads/status`,
  `GET /api/integrations/meta-ads/accounts`,
  `POST /api/integrations/meta-ads/select-account`,
  `POST /api/integrations/meta-ads/sync`, and
  `POST /api/integrations/meta-ads/disconnect`.
- **Persistence:** OAuth tokens and selected account metadata are stored in
  `DataSourceConnection`; daily campaign- and ad-level metrics and sync logs
  are stored in the existing advertising tables.
- **Errors:** Account discovery distinguishes authentication, rate-limit, and
  provider failures. Expired tokens update connection status; sync returns an
  explicit unsuccessful result and records sync errors.
- **Validation:** Focused tests passed for OAuth token persistence, account
  selection, pagination, campaign/ad Insights persistence, and expired-token
  handling. No Meta app credentials or live ad account were validated in this
  review.

For Google Ads, the implementation follows the current Cloud-project API
access model. `GOOGLE_ADS_DEVELOPER_TOKEN` is accepted as an optional legacy
header but Google documents it as sunset and ignored by current API servers; see
[`ads-and-gemini-setup.md`](./ads-and-gemini-setup.md) for the documented
developer-token transition. Google OAuth credentials may be shared with GA4,
but account selection and permissions remain provider-specific.

## Attribution and data boundaries

Google Ads and Meta Ads conversions/value are platform-attributed metrics, not
verified Shopify purchases. Shopify remains authoritative for orders and
revenue. The current evidence builder does not infer a campaign-to-product or
campaign-to-landing-page relationship without an explicit mapping. Shopify Web
Pixel tracking is not implemented in this phase.
