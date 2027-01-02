# RefundOS Deployment & Operations Runbook

This document describes the environment configuration, dependencies, database migrations, health checks, backup/restore, rollback strategy, and security considerations for deploying RefundOS.

---

## 1. Dependencies & Runtime Requirements

- **Python:** `>= 3.12` managed via `uv` (`uv sync --all-extras --frozen`)
- **Node.js & Frontend:** `>= 20` managed via `pnpm` (`pnpm install --frozen-lockfile`, `pnpm build`)
- **PostgreSQL:** `16+` with separate privileged migration role (`refundos`) and non-owner `NOBYPASSRLS` application role (`refundos_app`)
- **Redis:** `7+` for JWT revocation (`auth:revoked:{jti}`), LangGraph tenant-scoped checkpoints (`agent:ckpt:{tenant_id}:...`), and health checks
- **Containers:** Docker & Docker Compose (`docker-compose.yml` defines `postgres`, `redis`, `api`, `storefront`, `admin`, `support`)

---

## 2. Environment Variables

| Variable | Purpose | Production Requirement |
|---|---|---|
| `APP_ENV` | `development` / `staging` / `production` | Set to `production`; set `DEBUG=false` |
| `AUTH_TOKEN_SECRET` | HS256 JWT signing key | Must be a strong, unique random secret (`>= 32` chars); never use the local-dev placeholder |
| `CORS_ORIGINS` | Allowed frontend origins | Restrict to exact HTTPS origins for `storefront`, `admin`, and `support` |
| `DATABASE_URL` | Runtime DB URL (`refundos_app`) | Must use the non-owner `NOBYPASSRLS` role (`refundos_app`) |
| `DATABASE_MIGRATION_URL` | Alembic migration URL (`refundos`) | Used **only** during migration jobs, never by runtime API pods |
| `REDIS_URL` | Redis connection URL | Use TLS/auth in managed environments |
| `NEXT_PUBLIC_API_URL` | Public FastAPI URL for Next.js apps | Set at build/runtime to the public API HTTPS origin |
| `PAYMENT_PROVIDER`, `RAZORPAY_*` | Payment adapter config | Use `PAYMENT_PROVIDER=demo` for isolated simulation outside production or `razorpay` for test keys only (`rzp_live_*` is rejected by `Settings` and `RazorpayTestAdapter` in test mode) |

---

## 3. Database Migrations

Run migrations using the privileged `DATABASE_MIGRATION_URL` **before** rolling out new API containers:

```bash
set -a && source .env && set +a
uv run alembic upgrade head
```

Applied migration chain (Phases 0–7):
1. `0001_initial_baseline`
2. `0002_phase1_multitenancy_rls` (`tenants`, `users`, `tenant_memberships`, `audit_logs`, `refundos_app` role, RLS)
3. `0003_phase2_commerce_rls` (`products`, `customers`, `carts`, `cart_items`, `orders`, `order_items`, `payment_attempts`, `webhook_events`, RLS)
4. `0004_phase3_refund_domain_rls` (`refund_policies`, `return_requests`, `return_request_items`, `refund_requests`, `refund_decision_records`, `refund_approvals`, `refund_authorizations`, `refund_executions`, RLS)
5. `0005_phase7_notifications_rls` (`notification_outbox`, `in_app_notifications`, `notification_preferences`, RLS)

---

## 4. Service Startup & Health Checks

### Docker Compose (Local / Staging)
```bash
docker compose config --quiet
docker compose up -d --wait postgres redis
uv run alembic upgrade head
docker compose up -d api storefront admin support
```

### Health Check Endpoints
- **Liveness:** `GET /health` -> HTTP 200 `{"status":"ok","service":"RefundOS","version":"0.1.0"}`
- **Readiness:** `GET /health/ready` -> HTTP 200 verifying live PostgreSQL and Redis connectivity with latency metrics
- **Prometheus Metrics:** `GET /metrics` -> Prometheus text exposition format

### Razorpay refund updates

Subscribe the existing signed Razorpay test webhook at `/api/v1/webhooks/payments/razorpay` to `refund.processed` and `refund.failed` alongside payment events. Keep its webhook secret in the API environment. The handler checks the payment and refund IDs, amount and currency before recording a final result. Repeated events cannot change a terminal result.

The storefront also checks existing Razorpay refunds when a customer opens the refund list or detail page and every 30 seconds while visible. Each check uses the stored refund ID for a provider lookup only. If the provider ID is missing, investigate the original payment in Razorpay before using admin reconciliation, which may retry a submission.

### Background Processing & Outbox Dispatch
- Notification outbox processing (`process_notification_outbox`) and pending refund reconciliation (`reconcile_pending_refund_executions`) are idempotent and safe to run on a scheduled worker loop or triggered via admin operations endpoints (`POST /api/v1/operations/notifications/dispatch` and `POST /api/v1/operations/reconcile`).

---

## 5. Backup & Restore

- **PostgreSQL:** Take consistent logical backups (`pg_dump --format=custom`) or managed snapshots before every schema migration and on a regular daily schedule. Ensure backups include `refundos_app` role/grant definitions or recreate them via `alembic upgrade head`.
- **Redis:** Stores ephemeral JWT revocations (`auth:revoked:{jti}`) and LangGraph checkpoints (`agent:ckpt:{tenant_id}:...`). Enable AOF persistence (`appendonly yes`) if checkpoint survival across Redis restarts is required.

---

## 6. Rollback Strategy

1. **Application rollback:** Roll back API (`apps/api`) and Next.js (`storefront`, `admin`, `support`) container images to the previous verified release tag.
2. **Database rollback:** Prefer forward-compatible migrations. If an emergency schema rollback is required, restore from the pre-migration PostgreSQL snapshot or run `uv run alembic downgrade <target_revision>` (via `DATABASE_MIGRATION_URL`) only after verifying no active writes depend on new columns/tables.

---

## 7. Incident Response & Security Considerations

- **Never** grant `SUPERUSER` or `BYPASSRLS` to `refundos_app`.
- **Never** expose `AUTH_TOKEN_SECRET`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, or `RefundAuthorization` tokens in logs, API responses, or frontend bundles.
- **Reconciliation incidents:** If a payment provider timeout occurs, `RefundExecution` enters `reconciliation_required` (`reconciliation_status = 'pending'`). Use `POST /api/v1/operations/reconcile` (never blind duplicate refund creation) to reconcile with the provider.
- **Monitoring & Alerting:** Scrape `GET /metrics` and poll `GET /api/v1/operations/observability` for alert conditions (reconciliation backlog, elevated API error rates, notification dead-letter queue).

## Personal demo hosting plan

Use one [Render web service](https://render.com/docs/free) for the FastAPI Dockerfile at the repository root, with [Neon PostgreSQL](https://neon.com/docs/get-started/built-to-scale) and [Upstash Redis](https://upstash.com/pricing/redis). Verify role creation, RLS isolation and Redis script support on the selected plans before opening access. Use a separate migration job with the owner credentials. Set the API environment to staging, disable debug, generate unique secrets and use the demo payment provider. Do not publish seeded credentials or reuse the local database.

Import the same repository as three [Vercel projects](https://vercel.com/docs/monorepos/monorepo-faq) with roots `apps/storefront`, `apps/admin` and `apps/support`. Include files outside each root so `packages/ui/theme.css` is available. Set `NEXT_PUBLIC_API_URL` to the API HTTPS origin before building each project. Configure `CORS_ORIGINS` on the API for the three exact frontend origins. [Vercel Hobby](https://vercel.com/pricing) is for personal, noncommercial use.

The core web flows share one API. Additional agent and MCP processes are optional for those flows. Schedule outbox dispatch and reconciliation separately if unattended processing is needed. Free Render services sleep when idle. Test cold starts and the complete workflow before relying on the demo.

### Razorpay sandbox on Render and Vercel

1. On the Render API, set `PAYMENT_PROVIDER=razorpay`, `RAZORPAY_KEY_ID` (an `rzp_test_` ID), its matching `RAZORPAY_KEY_SECRET`, and a separate `RAZORPAY_WEBHOOK_SECRET`. Keep the same test account and key pair for existing orders. Include the exact storefront HTTPS origin in `CORS_ORIGINS`.
2. In Razorpay Test Mode, enable automatic capture and register `https://<render-api-host>/api/v1/webhooks/payments/razorpay` with the matching webhook secret. Subscribe to `payment.captured`. Optional `payment.authorized` and `payment.failed` events update intermediate and failure states. Preserve the raw body, signature and event ID headers through proxies. See [webhook validation](https://razorpay.com/docs/webhooks/validate-test/).
3. After approval, redeploy the API first. No migration is needed. Check that `GET /api/v1/status` reports `razorpay` and a public `razorpay_key_id`. A null key disables new sandbox checkout. Redeploy the Vercel storefront with `NEXT_PUBLIC_API_URL` set to the Render origin without an API path. No Razorpay environment variables belong on Vercel.
4. Sign in to the same store as the original customer. Open the pending order and select **Pay now**. Confirm [Standard Checkout](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/) displays test mode and the expected total. Dismiss it to check that the same order remains available. Never submit real payment details.

The authenticated `POST /api/v1/storefront/{tenant_slug}/orders/{order_id}/verify-payment` route validates the Checkout signature with the API key secret and stored provider order ID. A verified response records the payment ID and leaves the order pending. Only a signed matching `payment.captured` webhook marks a Razorpay order paid. If confirmation takes longer than the automatic refresh window (about 30 seconds), use **Refresh status** and check webhook delivery before attempting another payment. Demo checkout requires no Razorpay credentials.
