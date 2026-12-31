# RefundOS

Multi-tenant autonomous refund management SaaS for e-commerce businesses.

RefundOS automates genuine return, cancellation, and refund requests using a controlled multi-agent workflow while routing refunds above each tenant's configured approval threshold to an authorized human reviewer. Deterministic backend policy and authorization code—never an LLM—decides whether a financial operation is permitted.

> **Current Status:** Phase 7 (Product completion, operations, notifications, observability & E2E) — complete (verified). See [docs/PROGRESS.md](docs/PROGRESS.md) for verified implementation status, [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for deployment/runbook instructions, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the canonical architecture.

---

## Merchant onboarding and evidence (local upgrade)

Apply Alembic revision `0006_evidence` before running the updated API or MCP service. Back up evidence before downgrading because the downgrade removes file data. Older metadata-only uploads cannot be recovered from checksums.

In Admin, choose **Set up a store**. Set a single catalog currency, IANA time zone, flat tax percentage, shipping fee and optional free-shipping threshold. Money inputs use minor units. The form starts with zero tax, shipping and automatic approval. Review all values before creating the store. Admin order and operations timestamps use the configured zone. The storefront and reviewer interfaces display currency using the viewer's locale.

Example request for `POST /api/v1/tenants` using a fictional store and sample settings

```json
{
  "name": "Sample Home",
  "slug": "sample-home",
  "store": {"currency": "GBP", "time_zone": "Europe/London", "tax_bps": 0, "shipping_minor": 450, "free_shipping_minor": 7500},
  "return_window_days": 30,
  "auto_refund_threshold_minor": 0,
  "require_photo": true,
  "require_video": false
}
```

Legacy requests without a store profile retain the historical INR defaults. No foreign exchange, jurisdiction-specific tax calculations or additional live payment gateways are included. The return window still uses order creation time. Delivery-based deadlines require a delivery event source.

When a store requires photos or video, only saved uploads count. Missing files keep the case open. A human must verify the completed evidence before approval. Uploads accept JPEG, PNG, WebP and PDF up to 5 MiB or MP4 up to 25 MiB, with eight distinct files per request. PostgreSQL stores the bytes under tenant RLS. Header checks do not validate the content or prove an unboxing recording is continuous. Before accepting real customer media, validate tenant isolation in staging, configure retention and scanning, and size database and proxy limits for this workload.

## Architecture & Stack

- **Backend API:** Python, FastAPI, Pydantic Settings, SQLAlchemy 2.x (async / `asyncpg`), Alembic
- **Frontends:** Next.js (App Router), TypeScript, Tailwind CSS (`storefront`, `admin`, `support`)
- **Database & Cache:** PostgreSQL (shared tables + `tenant_id` + RLS in Phase 1+), Redis
- **Agent Orchestration (Phase 5):** LangGraph (`services/agent-engine` placeholder)
- **MCP Tool Boundary (Phase 4):** FastMCP (`services/mcp-server` placeholder)
- **Payments (Phase 2–3):** Built-in offline simulation and Razorpay test mode
- **Tooling & CI:** `uv`, `pnpm`, Docker / Docker Compose, Pytest, Ruff, GitHub Actions

## Repository Layout

```text
RefundOS/
├── apps/
│   ├── api/                 # FastAPI application (port 8000)
│   ├── storefront/          # Customer e-commerce experience (port 3000)
│   ├── admin/               # Tenant administration console (port 3001)
│   └── support/             # Human reviewer approval portal (port 3002)
├── services/
│   ├── agent-engine/        # LangGraph workflow service (Phase 0 placeholder)
│   └── mcp-server/          # FastMCP tool server (Phase 0 placeholder)
├── packages/
│   ├── database/            # SQLAlchemy async engine, session, base models
│   ├── tenant-context/      # Tenant identity/context contracts
│   ├── policy-engine/       # Deterministic policy engine scaffolding
│   └── shared-schemas/      # Shared typed contracts
├── migrations/              # Alembic async migrations
├── tests/                   # unit/, integration/, security/
├── docs/
│   ├── ARCHITECTURE.md      # Canonical architecture specification
│   └── PROGRESS.md          # Verified progress and test log
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Prerequisites

- **Python** `>= 3.12` and [`uv`](https://docs.astral.sh/uv/)
- **Node.js** `>= 20` and [`pnpm`](https://pnpm.io/)
- **Docker** & **Docker Compose** (for local PostgreSQL, Redis, and containerized services)

On macOS with Homebrew:
```bash
brew install uv pnpm
```

## Environment Setup

For a new local database, generate a private configuration once. Keep an existing `.env` if you already have one.

```bash
(
  set -euC
  umask 077
  owner=$(openssl rand -hex 24)
  runtime=$(openssl rand -hex 24)
  cat > .env <<EOF
POSTGRES_PASSWORD=$owner
POSTGRES_APP_PASSWORD=$runtime
DATABASE_MIGRATION_URL=postgresql+asyncpg://refundos:$owner@localhost:5432/refundos
DATABASE_URL=postgresql+asyncpg://refundos_app:$runtime@localhost:5432/refundos
REDIS_URL=redis://localhost:6379/0
AUTH_TOKEN_SECRET=$(openssl rand -hex 32)
CORS_ORIGINS=http://localhost:3000,http://localhost:3001,http://localhost:3002
EOF
)
```

See [deployment settings](docs/DEPLOYMENT.md) for optional integrations. Keep credentials local and use sandbox payment keys only.

## Local Development

### 1. Start Backing Services (PostgreSQL & Redis)

```bash
docker compose up -d postgres redis
```

Validate the Compose configuration at any time:
```bash
docker compose config
```

### 2. Backend (FastAPI)

Install Python dependencies:
```bash
uv sync --all-extras
```

Run database migrations (uses `DATABASE_MIGRATION_URL` as the privileged `refundos` role; creates `refundos_app` `NOBYPASSRLS` role and RLS policies):
```bash
set -a && source .env && set +a
uv run alembic upgrade head
```

Start the FastAPI development server (port `8000`, uses `DATABASE_URL` as `refundos_app`):
```bash
set -a && source .env && set +a
uv run uvicorn refundos_api.main:get_app --factory --reload --host 0.0.0.0 --port 8000
```

Health endpoints:
- `GET http://localhost:8000/health`
- `GET http://localhost:8000/health/ready`
- `GET http://localhost:8000/docs` (OpenAPI)

### 3. Frontends (Next.js)

Install Node workspace dependencies:
```bash
pnpm install --frozen-lockfile
```

Run individual apps or all workspace apps:
```bash
pnpm dev
```

Default local ports:
- **Storefront:** `http://localhost:3000`
- **Tenant Admin:** `http://localhost:3001`
- **Support / Reviewer Portal:** `http://localhost:3002`

## Free local demo

Use a separate local database with the migrations applied. Set `PAYMENT_PROVIDER=demo` in your private environment, then run the following commands. This creates sample accounts with predictable passwords, so keep this dataset off public servers.

```bash
set -a && source .env && set +a
uv run python scripts/seed_demo_data.py
PAYMENT_PROVIDER=demo docker compose up -d --build --wait api storefront admin support
```

Open [Acme Store](http://localhost:3000/?tenant=acme-store) using the sample customer in [the local seed script](scripts/seed_demo_data.py). Place a demo order from the catalog and open its refund form. With the default policy, an eligible mouse refund completes automatically. A monitor refund goes to [Support](http://localhost:3002/). Sign in as the sample reviewer, select Acme Store and open Approvals. Confirm approval, then choose **Complete demo refund**. Refresh the customer timeline to see the payment result.

The simulator never contacts a gateway, sends money or accepts external payment webhooks. It is blocked in production. Existing Razorpay attempts retain their original provider. Create new demo orders when switching modes.

## Testing & Linting

### Backend
```bash
# Use a disposable local database. Integration and security tests create records.
set -a && source .env && set +a
docker compose up -d --wait postgres redis
uv sync --frozen --extra dev
uv run --extra dev alembic upgrade head
uv run --extra dev pytest
uv run --extra dev mypy
uv run --extra dev ruff check .
uv run --extra dev ruff format --check .
```

### Frontend
```bash
pnpm lint
pnpm typecheck
pnpm test
pnpm build
pnpm exec playwright install chromium
pnpm test:e2e
```

Playwright starts production servers on ports 3100–3102. Its workflow tests intercept API calls. The Python integration suite exercises the API against PostgreSQL and Redis.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Canonical project architecture, security model, multi-agent workflow, and phased roadmap
- [docs/AUTH_AND_RLS.md](docs/AUTH_AND_RLS.md) — Authentication, role hierarchy, `refundos`/`refundos_app` DB role separation, and PostgreSQL RLS
- [docs/COMMERCE_AND_PAYMENTS.md](docs/COMMERCE_AND_PAYMENTS.md) — Commerce catalog, checkout inventory locking, tax/shipping rules, and Razorpay test-mode webhooks
- [docs/REFUND_DOMAIN.md](docs/REFUND_DOMAIN.md) — Refund domain, deterministic policy engine, durable authorization boundary, and reconciliation
- [docs/MCP_INTEGRATION.md](docs/MCP_INTEGRATION.md) — FastMCP tool catalog, Bearer JWT auth, strict input schemas, and security boundaries
- [docs/AGENT_ORCHESTRATION.md](docs/AGENT_ORCHESTRATION.md) — LangGraph 8-node workflow, Redis checkpointer, MCP client, and prompt-injection guards
- [docs/CUSTOMER_EXPERIENCE.md](docs/CUSTOMER_EXPERIENCE.md) — Customer storefront return/refund flows, evidence upload validation, and timeline UX
- [docs/HUMAN_APPROVAL.md](docs/HUMAN_APPROVAL.md) — Reviewer approval portal, separation of duties, and decoupled execution boundary
- [docs/ADMIN_OPERATIONS.md](docs/ADMIN_OPERATIONS.md) — Admin analytics (strictly per-currency), refund operations center, and reconciliation
- [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md) — Transactional outbox, in-app/email delivery worker, and notification preferences
- [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) — Prometheus `/metrics`, operational alerts, and structured logging
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — Deployment runbook, environment config, migrations, backup/restore, and rollback
- [docs/PROGRESS.md](docs/PROGRESS.md) — Current phase status, verified facts, test results, and known gaps
