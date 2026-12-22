# Advertising and Gemini Setup

Google Ads and Meta Ads are optional, read-only data sources. Shopify remains the
source of truth for orders and revenue. Advertising-platform conversions and
conversion value are stored separately and must not be interpreted as verified
Shopify purchases.

## Google Ads

The default API version is **v26** and the OAuth scope is
`https://www.googleapis.com/auth/adwords`.

1. In Google Cloud Console, create or select a project, enable the Google Ads
   API, and create OAuth web credentials.
2. Register
   `http://localhost:8000/api/integrations/google-ads/callback` as an authorized
   redirect URI for local development.
3. Configure `GOOGLE_ADS_CLIENT_ID`, `GOOGLE_ADS_CLIENT_SECRET`, and
   `GOOGLE_ADS_REDIRECT_URI` in the backend environment. The Ads credentials
   fall back to `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` if dedicated Ads
   values are blank. Register the Ads callback URI above on whichever OAuth
   client is used; Google requires an exact match.
4. Google Ads API access is assigned to the Cloud project. Newly enabled
   projects receive Test access, which only works with test accounts. Apply for
   Explorer access to query production accounts (currently limited to 2,880
   operations/day); request higher access if the product's usage requires it.
5. OAuth tokens are encrypted at rest. The merchant must choose an accessible
   customer account before reporting can be synchronized. Manager accounts are
   discovered with their accessible client accounts and the appropriate
   `login-customer-id` is selected server-side.

`GOOGLE_ADS_DEVELOPER_TOKEN` is an optional legacy header setting. Google
documents developer tokens as sunset on September 9, 2026; the API may ignore
this header, and it does not grant API access. Access is controlled by the
Google Cloud project's access level. Do not treat adding a developer token as a
fix for `INVALID_ARGUMENT`; inspect the API's detailed `GoogleAdsFailure`
errors and the project/account permissions.

For local development, put these values in the repository-root `.env` file.
Docker Compose forwards the OAuth values to the backend container. Restart the
backend after changing them because settings are loaded when the process starts.
In production, use HTTPS callback URLs on the deployed API host and register
those exact URLs with the provider. The backend rejects missing client/app
credentials and redirect URIs that do not match the connector callback route.

Official references:

- [Google Ads API access levels](https://developers.google.com/google-ads/api/docs/api-policy/access-levels)
- [Google Ads API developer token transition](https://developers.google.com/google-ads/api/docs/api-policy/developer-token)
- [Google Ads API release notes](https://developers.google.com/google-ads/api/docs/release-notes)

## Meta Ads

Current configuration uses Marketing API / Graph API **v27.0** and requests
only `ads_read`.

1. Create a Meta app with the use case and OAuth redirect settings required for
   the Marketing API.
2. Add
   `http://localhost:8000/api/integrations/meta-ads/callback` as a valid OAuth
   redirect URI.
3. Configure `META_APP_ID`, `META_APP_SECRET`, and `META_REDIRECT_URI` in the
   backend environment. Meta requires the configured redirect URI to match the
   app's valid OAuth redirect URI exactly.
4. Use an app mode and test users/ad accounts appropriate to development. Before
   connecting external merchants, complete Meta's applicable business
   verification, app review, and Marketing API access-tier/permission approval
   requirements. Development-mode credentials do not grant arbitrary external
   account access.
5. Merchants select an ad account returned by Meta's account-discovery endpoint.
   The integration only reads Insights and does not request campaign-management
   access.

Official references:

- [Marketing API changelog](https://developers.facebook.com/documentation/ads-commerce/marketing-api/marketing-api-changelog/)
- [Graph API version changelog](https://developers.facebook.com/documentation/development/graph-api/changelog/version27.0/)
- [Meta App Review](https://developers.facebook.com/docs/app-review/)

## Gemini CRO generation

Gemini uses the official `google-genai` SDK. Set these backend-only values:

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=
GEMINI_MODEL=
GEMINI_TIMEOUT_SECONDS=30
```

Set `GEMINI_MODEL` to a model available to the supplied API key. The application
does not assume a model is available; if the key or model is missing, or Gemini
fails, deterministic recommendations are used. Do not put the key in frontend
configuration or commit it.

Merchants must explicitly enable Gemini data-processing consent on the
Recommendations page before any aggregated store performance evidence is sent
to Gemini. Consent is persisted per authenticated merchant and is checked for
each diagnosis or generation request. Without consent, the deterministic
provider is used. Generation only occurs through an explicit action, not on
dashboard loads. The prompt excludes internal store, leak, and product IDs;
product names are replaced with a generic reference and raw price/COGS values
are omitted. It does not include customer-identifiable data, raw visitor events,
credentials, or tokens. The UI shows whether Gemini is enabled without
disclosing credentials. Evidence and recommendations are cached by evidence
hash, model, and prompt version. Review Google's current data-processing terms
before enabling consent.

Never use an API key pasted into chat, issue trackers, or source control. Revoke
an exposed key and configure a replacement in the backend environment or secret
manager.

## Validation and release checks

Run backend migrations after configuring the database:

```powershell
cd backend
alembic upgrade head
pytest
```

From `frontend`, run:

```powershell
npm test
npm run build
```

Mocked tests do not prove external OAuth approval or live API access. Verify
production account access using the relevant Google Cloud project access level
and a Meta app with the required review and access approvals.
