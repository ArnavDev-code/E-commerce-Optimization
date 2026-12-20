# Temporary hosted demo on Render

One web service serves both the API and the web app, with a free Postgres
database. It is meant for showing stakeholders a link, not for real merchants.

## Deploy

1. Push this repository to GitHub, with `Dockerfile` and `render.yaml` on the branch you deploy.
2. In Render: **New → Blueprint**, pick the repository and branch, then **Apply**.
3. Wait for the first build (about 5–8 minutes). Render shows the address, for
   example `https://funnelleak.onrender.com`.
4. Open it and click **Explore the demo store**.

## What the demo includes

- The seeded demo store (24 products, simulated storefront events and conversion leaks).
- Recommendations from the built-in rule engine. No AI key is set, so no data
  leaves for an AI provider.
- Sign-up is open to anyone with the link. Share it only with people you trust,
  and delete the service afterwards.

## Things to know

- **Cold start:** the free web service sleeps after 15 minutes without traffic
  and takes about a minute to wake. Open the link a few minutes before a meeting.
- **Database:** the free Postgres database is deleted after 30 days.
- **Shopify, Google and Meta connections do not work** on this address until
  their redirect addresses and keys are configured for it.
- **Turn on AI recommendations (optional):** add `GEMINI_API_KEY` and set
  `LLM_PROVIDER` to `gemini` in the service's Environment tab. Use a key you can revoke.

## Take it down

Delete the web service and the database in the Render dashboard.
