# FunnelLeak AI

**Revenue Recovery Intelligence for Shopify**

FunnelLeak AI identifies exactly where your Shopify store is losing revenue—and tells you how to fix it. It connects to your store and analytics, analyzes every stage of your conversion funnel using AI-powered diagnostics, and delivers prioritized, actionable recommendations with estimated revenue impact.

---

## Features (MVP)

- **Funnel Analysis Dashboard** — Visualize your full conversion funnel from session → product view → add to cart → checkout → purchase, with stage-by-stage drop-off rates
- **Leak Detection Engine** — Automatically identifies conversion problems across products, categories, and funnel stages using statistical analysis and AI
- **Revenue Impact Scoring** — Every detected leak is scored by estimated weekly revenue loss so you fix the highest-impact issues first
- **AI-Powered Recommendations** — Get specific, actionable fixes for each leak (e.g., "Product X has a 73% cart-abandonment rate—add urgency messaging and simplify checkout")
- **Product-Level Intelligence** — Deep-dive into individual product performance with conversion metrics, variant analysis, and pricing insights
- **Demo Mode** — Fully functional out of the box with 24 pre-seeded products and realistic conversion data, no Shopify account required

---

## Tech Stack

| Layer      | Technology                                    |
| ---------- | --------------------------------------------- |
| Frontend   | React 19, TypeScript, Vite, Tailwind CSS, Recharts |
| Backend    | Python 3.12, FastAPI, SQLAlchemy 2.0, Pandas |
| Database   | PostgreSQL 16 with Alembic migrations         |
| AI         | Optional Gemini/OpenAI provider with deterministic fallback |
| DevOps     | Docker Compose, hot-reload in dev             |

---

## Quick Start

### Prerequisites

- **Docker** and **Docker Compose** (recommended)
- OR: Python 3.12+, Node.js 20+, PostgreSQL 16+

### Using Docker (Recommended)

```bash
# 1. Clone the repo
git clone https://github.com/your-org/funnelleak-ai.git
cd funnelleak-ai

# 2. Copy environment config
cp .env.example .env

# 3. Generate three different values and put them in POSTGRES_PASSWORD,
#    SECRET_KEY, and ENCRYPTION_KEY in .env, in that order:
python -c "import secrets; print(secrets.token_hex(24))"
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"

# 4. Start everything (migrations run before the backend starts)
docker compose up --build
```

Open [http://localhost:5173](http://localhost:5173). With `DEMO_MODE=true`,
the dashboard loads the demo dataset. Docker Compose keeps the API keys and
OAuth secrets in the backend container; do not put secrets in frontend variables.
The Compose file is for local development. Use a secret manager, TLS/reverse
proxy, production database credentials, and production OAuth URLs when deploying.

### Manual Setup

Create `.env` from `.env.example` and configure the database URL, `SECRET_KEY`,
and `ENCRYPTION_KEY` before starting the services. Run Alembic migrations before
launching the backend; application startup does not create or alter the schema.

#### Backend

```bash
cd backend
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS / Linux:
# source venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

The API is now running at [http://localhost:8000](http://localhost:8000).

#### Frontend

```bash
cd frontend
npm install
npm run dev
```

The dashboard is now running at [http://localhost:5173](http://localhost:5173).

---

## Demo Mode

Set `DEMO_MODE=true` (the default) to run FunnelLeak AI without connecting a real Shopify store.

Demo mode pre-seeds the database with **24 products** across multiple categories, each with realistic conversion data and **deliberate conversion problems** for the leak detection engine to find. This includes:

- Products with abnormally high cart-abandonment rates
- Categories with low add-to-cart rates
- Pricing outliers that suppress conversion
- Seasonal patterns and traffic anomalies

Demo mode is perfect for evaluating the platform, developing new features, or running demos without exposing real store data.

---

## API Documentation

Interactive API docs are available when the backend is running:

- **Swagger UI**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc**: [http://localhost:8000/redoc](http://localhost:8000/redoc)

---

## Project Structure

```
FunnelLeak-AI/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI route handlers
│   │   ├── demo/           # Demo fixtures and seeding
│   │   ├── engine/         # Analytics, leak detection, diagnosis, CRO evidence
│   │   ├── integrations/   # Connector registry and provider clients
│   │   ├── llm/            # Gemini/OpenAI providers and fallback
│   │   ├── models/         # SQLAlchemy ORM models
│   │   ├── schemas/        # Pydantic request/response schemas
│   │   ├── shopify/        # Shopify OAuth, sync, tokens, webhooks
│   │   ├── utils/          # Security and statistics helpers
│   │   ├── config.py       # Central environment configuration
│   │   └── main.py         # Application entry point
│   ├── alembic/            # Database migrations
│   ├── tests/              # Backend test suite
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/            # API client
│   │   ├── components/     # Shared and integration UI
│   │   ├── context/        # Authentication context
│   │   ├── pages/          # Route-level views and tests
│   │   ├── types/          # TypeScript type definitions
│   │   └── utils/          # Formatting helpers
│   ├── Dockerfile
│   └── package.json
├── docs/                   # Setup guides and API reference
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## Environment Variables

See [`.env.example`](.env.example) for all available configuration options, including:

- Database connection and PostgreSQL credentials
- Application environment, JWT signing key, access-token lifetime, and Fernet encryption key
- Shopify API credentials and OAuth configuration
- GA4 OAuth credentials (the legacy service-account settings are unused by the active OAuth connector)
- Google Ads OAuth credentials and API configuration
- Meta app credentials and API configuration
- LLM provider selection and optional Gemini key/model

PostHog credentials are entered through the authenticated Integrations page,
then encrypted in the database; they are not environment variables.

---

## Development Phases

| Area | Current implementation status |
| ---- | ----------------------------- |
| Foundation, models, and auth | Implemented; backend suite passes locally |
| Shopify OAuth, sync, and webhooks | Implemented; requires live merchant/OAuth validation |
| Analytics (GA4, PostHog, Mixpanel, ads) | Connectors and analytics engine implemented; provider access not live-validated |
| Leak detection and diagnosis | Deterministic product rules plus store-level GA4/PostHog funnel checks; no automatic campaign-to-product attribution |
| AI CRO recommendations | Consent-gated Gemini with validated structured output and deterministic fallback; live Gemini access not validated |
| CRO experiments | Merchant-scoped experiment tracking and measured outcome entry; significance is not inferred |
| Frontend dashboard and integrations UI | Implemented; recommendations now run evaluation and provide evidence-aware empty states |
| Infrastructure and release readiness | In progress; configure production secrets, validate with Docker/PostgreSQL and external accounts |

Implementation is not proof of external provider access. See the
[integration readiness matrix](docs/integration-readiness.md) for per-provider
credentials, permissions, endpoints, persistence, error handling, and validation status.

---

## Documentation

- [Shopify Integration Setup](docs/shopify-setup.md)
- [GA4 Integration Setup](docs/ga4-setup.md)
- [Advertising and Gemini Setup](docs/ads-and-gemini-setup.md)
- [Integration Readiness Matrix](docs/integration-readiness.md)
- [API Reference](docs/api-reference.md)

---

## License

MIT
