# RefundOS Progress

Last updated: 2026-12-29
Current phase: Phase 7 — Product completion & operations
Overall status: Phases 0–7 complete (verified)

## Verified repository facts
- Repository: RefundOS
- Verification branch: `fix/pre-deployment-hardening`
- Baseline commit: `5d1e1b9`
- Runtime versions:
  - Python: 3.14.6
  - uv: 0.13.15
  - Node.js: v26.13.0
  - npm: 11.20.0
  - pnpm: 12.29.0
  - Docker: running (`docker info` succeeded)
- Services that boot and pass healthchecks:
  - `refundos-postgres` (`postgres:16-alpine`): `Up (healthy)` on `0.0.0.0:5432->5432/tcp` (PostgreSQL 16.14)
  - `refundos-redis` (`redis:7-alpine`): `Up (healthy)` on `0.0.0.0:6379->6379/tcp` (Redis 7.4.10)
  - `refundos_api.main:get_app` (FastAPI): verified in Phase 0 live boot (`/health`, `/health/ready`, `/api/v1/status` HTTP 200) and Phase 1–7 test suites
  - `refundos_mcp.server:create_mcp_server` (FastMCP 3.4.15): verified via Phase 4–7 test suites
  - `refundos_agent.graph` (LangGraph 1.1.10): verified via Phase 5–7 test suites
  - Next.js apps (`storefront`, `admin`, `support`): verified via `pnpm lint`, `pnpm typecheck`, `pnpm build`, Vitest (`storefront` & `support`), and Playwright Chromium E2E (`pnpm test:e2e`)

## Milestones
| Milestone | Status | Evidence |
|---|---|---|
| Phase 0 — Foundation | Complete | `docker compose config --quiet` passed; `postgres` & `redis` healthy; 3 Phase 0 integration tests passed; live FastAPI `/health`, `/health/ready`, `/api/v1/status` HTTP 200; 21 Phase 0 unit/security tests passed; `pnpm lint/typecheck/build` passed |
| Phase 1 — Multi-tenancy | Complete | `alembic upgrade head` (`0001_initial_baseline` -> `0002_phase1_multitenancy_rls`) passed; `ruff format --check .`, `ruff check .`, `mypy apps/api packages` passed; 32 passed in `uv run pytest -v`; `pnpm lint/typecheck/build` passed |
| Phase 2 — Commerce | Complete | `alembic upgrade head` (`0002_phase1_multitenancy_rls` -> `0003_phase2_commerce_rls`) passed; `ruff format --check .`, `ruff check .`, `mypy apps/api packages` passed; 41 passed in `uv run pytest -v`; `pnpm lint/typecheck/build` passed across all 3 apps |
| Phase 3 — Refund domain | Complete | `alembic upgrade head` (`0003_phase2_commerce_rls` -> `0004_phase3_refund_domain_rls`) passed; `ruff format --check .` (83 files), `ruff check .`, `mypy apps/api packages` (54 files) passed; 50 passed in `uv run pytest -v`; `pnpm lint/typecheck/build` passed |
| Phase 4 — MCP | Complete | `ruff format --check .` (91 files), `ruff check .`, `mypy apps/api packages services/mcp-server` (59 files) passed; `uv run pytest -v` -> 55 passed in 6.26s; `pnpm lint/typecheck/build` passed |
| Phase 5 — Agents | Complete | `ruff format --check .` (102 files), `ruff check .`, `mypy apps/api packages services/mcp-server services/agent-engine` (66 files) passed; `uv run pytest -v` -> 65 passed in 8.34s; zero direct DB/Razorpay imports in `services/agent-engine/` |
| Phase 6 — Human approval | Complete | `ruff format --check .` (106 files), `ruff check .`, `mypy apps/api packages services/mcp-server services/agent-engine` (66 files) passed; `uv run pytest -v` -> 69 passed in 8.65s; `pnpm --filter @refundos/storefront test` (3 passed), `pnpm --filter @refundos/support test` (2 passed), `pnpm lint/typecheck/build` passed |
| Phase 7 — Operations | Complete | `alembic upgrade head` (`0004_phase3_refund_domain_rls` -> `0005_phase7_notifications_rls`) passed; `ruff format --check .` (123 files), `ruff check .`, `mypy apps/api packages services/mcp-server services/agent-engine` (73 files) passed; `uv run pytest -v` -> 73 passed in 16.80s; `pnpm test` (`storefront` 3, `support` 2), `pnpm lint/typecheck/build` passed; `pnpm test:e2e` -> 4 passed (3.7s, Playwright Chromium) |

## Local verification on 2026-12-29

- All 82 Python tests passed with the schema migrated from scratch, a non-owner application role, PostgreSQL 16 and Redis 7. Python 3.14 emitted pytest-asyncio deprecation warnings.
- Ruff lint and formatting passed. Strict mypy checks passed across 73 files.
- All three frontend apps passed lint, type checking and production builds. Five Vitest tests and five Playwright Chromium tests passed. Browser workflow tests use mocked API responses.
- All four application images built locally. API health, readiness, status, storefront home and orders, admin operations and support approvals returned HTTP 200.
- Order history now fetches items and payments once per batch of up to 500 orders. PostgreSQL groups analytics by UTC day, currency and status. Dashboard filters apply on submit.

## Implemented
- **Phase 0 (Infrastructure, Docs, Frontends, Base API):**
  - `.gitignore`, `.env.example`, `docker-compose.yml`, `.github/workflows/ci.yml`, `docs/ARCHITECTURE.md`, `docs/PROGRESS.md`, `README.md`.
  - Next.js 16.5.1 (App Router, TypeScript, Tailwind CSS v4) apps in `apps/storefront`, `apps/admin`, and `apps/support` with `Dockerfile`s.
  - FastAPI app factory, health endpoints (`/health`, `/health/ready`, `/api/v1/status`), structured JSON logging, correlation IDs, error handlers, CORS, and OpenAPI docs.
- **Phase 1 (Multi-tenancy, Auth, RBAC, PostgreSQL RLS):**
  - Database role separation (`refundos` migration owner vs `refundos_app` `NOBYPASSRLS` runtime role), documented in `docs/AUTH_AND_RLS.md`.
  - Models (`Tenant`, `User`, `TenantMembership`, `AuditLog`), migration `0002_phase1_multitenancy_rls.py` with `ENABLE`/`FORCE ROW LEVEL SECURITY` and `SECURITY DEFINER` pre-tenant functions.
  - Auth & RBAC: Argon2id hashing, HS256 JWT, Redis token revocation, `/api/v1/auth/*`, `/api/v1/tenants/*`, `/api/v1/platform/tenants`.
- **Phase 2 (Commerce Foundation & Sandbox Payments):**
  - Documentation: `docs/COMMERCE_AND_PAYMENTS.md`.
  - Models (`Product`, `Customer`, `Cart`, `CartItem`, `Order`, `OrderItem`, `PaymentAttempt`, `WebhookEvent`), migration `0003_phase2_commerce_rls.py`, `RazorpayTestAdapter` (rejecting `rzp_live_*`), `/api/v1/products`, `/api/v1/orders`, `/api/v1/storefront/{tenant_slug}/...`, `/api/v1/webhooks/payments/razorpay`, and Phase 2 frontend integrations.
- **Phase 3 (Refund Domain, Deterministic Policy Engine & Durable Execution):**
  - Documentation: `docs/REFUND_DOMAIN.md`.
  - Deterministic policy engine (`packages/policy-engine/refundos_policy_engine/refund_policy.py`), 8 refund domain models & `0004_phase3_refund_domain_rls.py` with RLS, `execute_authorized_refund` (`SELECT ... FOR UPDATE` revalidation) and `reconcile_pending_refund_executions`, and customer/admin/reviewer `/api/v1` refund & approval endpoints.
- **Phase 4 (MCP Integration):**
  - Documentation: `docs/MCP_INTEGRATION.md`.
  - FastMCP 3.4.15 server in `services/mcp-server/refundos_mcp/` exposing 12 authenticated, tenant-isolated tools across 8 groups with `extra="forbid"` input validation, Bearer JWT + Redis revocation, `NOBYPASSRLS` RLS binding, strictly read-only approval tools, and no approve/reject/execute tools.
- **Phase 5 (LangGraph Agent Orchestration):**
  - Documentation: `docs/AGENT_ORCHESTRATION.md`.
  - LangGraph 1.1.10 service in `services/agent-engine/refundos_agent/`: 8-node `StateGraph` with prompt-injection sanitization, conditional routing, `interrupt`/`Command(resume=...)` pause/resume, `FastMCPToolClient` with `asyncio.wait_for` timeouts and read-only retries, `OpenAICompatibleProvider` + `DeterministicMockLLMProvider`, and tenant-scoped `RedisCheckpointSaver`.
- **Phase 6 (Customer Refund Experience & Human Approval Portal):**
  - Documentation: `docs/CUSTOMER_EXPERIENCE.md`, `docs/HUMAN_APPROVAL.md`.
  - Customer eligibility preview, `GET /returns`, MIME + 5 MB validated evidence upload, sanitized timeline, decoupled `/approve` (separation of duties + `SELECT ... FOR UPDATE` + `RefundAuthorization`) vs `/execute`, mandatory rejection note, `apps/storefront` `/refunds` & `/refunds/[requestId]`, `apps/support` `/approvals` & `/approvals/[requestId]`.
- **Phase 7 (Product Completion, Operations, Notifications, Observability & E2E):**
  - Documentation: `docs/ADMIN_OPERATIONS.md`, `docs/NOTIFICATIONS.md`, `docs/OBSERVABILITY.md`, `docs/DEPLOYMENT.md`.
  - Transactional outbox & notifications (`NotificationOutbox`, `InAppNotification`, `NotificationPreference`, migration `0005_phase7_notifications_rls.py` with RLS, `enqueue_notification`, `process_notification_outbox` with `FOR UPDATE SKIP LOCKED`, `LoggingEmailTransport`, `/api/v1/notifications/*`, and `/notifications` UI in `storefront` & `support`).
  - Admin Operations & Analytics (`/api/v1/operations/analytics`, `/analytics/export`, `/refunds`, `/reconcile`, `/notifications/dispatch`, `/observability`, and `apps/admin` `/operations` UI with strictly per-currency `currency_metrics`).
  - Observability (`MetricsRegistry`, `evaluate_operational_alerts`, `GET /metrics` Prometheus text exposition, non-invasive MCP/Agent hooks).
  - Playwright Chromium E2E suite (`playwright.config.ts`, `e2e/refundos.spec.ts`, `pnpm test:e2e`).

## External services

SMTP delivery was tested with a mock. Live SMTP, LLM and Razorpay sandbox calls require provider credentials and separate validation. Live Razorpay keys remain disabled.

## Decisions made
- 2026-12-14 — Use `uv` for Python workspace/dependency management and `pnpm` for Next.js frontend workspaces — aligns with Phase 0 tooling setup and fast reproducible builds.
- 2026-12-14 — Separate `refundos` (migration owner) from `refundos_app` (`NOBYPASSRLS`) and use narrowly scoped `SECURITY DEFINER` functions for pre-tenant and webhook-resolution operations — ensures PostgreSQL RLS is strictly enforced on all runtime queries without granting `BYPASSRLS`.
- 2026-12-14 — Auto-provision `Customer` records per tenant for authenticated storefront users without creating `TenantMembership` — keeps shoppers isolated from internal tenant roles.
- 2026-12-14 — Enforce a `SELECT ... FOR UPDATE` revalidation boundary and one-time `RefundAuthorization` before every provider refund call — guarantees deterministic policy and human approval cannot be bypassed.
- 2026-12-14 — Enforce `extra="forbid"` on all MCP tool input schemas and exclude `approve`/`reject`/`execute_refund` tools from MCP — prevents model-supplied `tenant_id` injection and keeps financial authorization strictly in FastAPI.
- 2026-12-14 — Keep `services/agent-engine` completely isolated from SQLAlchemy and payment adapters (`FastMCPToolClient` + `RedisCheckpointSaver` only) — enforces the MCP tool boundary and prevents LLM bypasses.
- 2026-12-14 — Decouple `/api/v1/approval-tickets/{request_id}/approve` from payment execution (`/api/v1/refund-requests/{request_id}/execute`) and enforce separation of duties — ensures approval records authorization without inline provider side effects and blocks self-approval.
- 2026-12-14 — Keep analytics monetary totals strictly separated per currency (`currency_metrics: dict[str, ...]`) and enqueue notifications via transactional outbox — prevents invalid cross-currency sums and ensures notifications never emit for rolled-back transactions.

## Next task
Plan hosting, secret management, trusted proxy settings and provider validation before deployment.
