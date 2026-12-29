# Authentication, Authorization & PostgreSQL RLS

This document describes the Phase 1 security architecture for RefundOS: authentication, tenant-scoped RBAC, database role separation, and PostgreSQL Row-Level Security (RLS).

---

## 1. Authentication Architecture

### Password Hashing
- Passwords are hashed using **Argon2id** (`argon2-cffi`).
- Email addresses are normalized to lowercase before storage and lookup.
- Login failures return a generic `401 Unauthorized` response without disclosing whether an account exists for the submitted email.
- Login and registration endpoints enforce atomic Redis-backed rate limiting by client IP and normalized email hash (`AUTH_RATE_LIMIT_*` settings), returning HTTP `429` when exceeded and failing closed (`503`) if Redis is unavailable.

### JWT Access Tokens & Redis Revocation
- Access tokens are signed with **HS256** (`pyjwt`) using `AUTH_TOKEN_SECRET` (minimum 32 characters in non-empty configuration).
- Standard claims:
  - `sub`: Authenticated user UUID
  - `jti`: Unique token identifier (UUID) used for revocation
  - `tid`: Optional active tenant UUID (set via `POST /api/v1/tenants/switch` or tenant-scoped issuance)
  - `iat` / `exp`: Issued-at and expiration timestamps
- **Revocation:** `POST /api/v1/auth/logout` records the token's `jti` in **Redis** with a TTL matching the remaining token lifetime. Authenticated dependencies verify that the `jti` has not been revoked before accepting any request.

### Auth Endpoints
- `POST /api/v1/auth/register` — Register a new user account
- `POST /api/v1/auth/login` — Authenticate with email/password and receive an HS256 JWT
- `POST /api/v1/auth/logout` — Revoke the current access token `jti` in Redis
- `GET /api/v1/auth/me` — Return the authenticated user's profile

---

## 2. Role Hierarchy & Authorization

### Platform-Level Role
- `is_platform_admin` (boolean on `users`, default `false`): Grants access to platform administration endpoints (such as `GET /api/v1/platform/tenants`). Every privileged platform admin access writes an `AuditLog` entry.

### Tenant-Scoped Roles (`tenant_memberships.role`)
Every user's access within a tenant is governed by an active `TenantMembership` record (`status` in `invited | active | suspended`):

| Role | Scope |
|---|---|
| `owner` | Full control over the tenant, settings, and member roles. Enforced to at most one active owner per tenant via a partial unique index on `(tenant_id) WHERE role = 'owner' AND status = 'active'` and domain-level validation. |
| `admin` | Manage tenant operations and members within granted permissions. |
| `refund_reviewer` | Authorized to access reviewer-scoped endpoints (e.g., `GET /api/v1/tenants/current/reviewer-check`) and, in later phases, approve/reject high-value refund tickets. |
| `customer` | Customer-scoped access for storefront interactions. |

### Tenant Resolution Rules
- **Never trust client-supplied `tenant_id`** in headers, query parameters, or request bodies as proof of access.
- Active tenant context is derived from the validated JWT (`tid` claim) and verified against an active `TenantMembership` in PostgreSQL.
- Switching tenants (`POST /api/v1/tenants/switch`) validates that the user holds an `active` membership in the target tenant and issues a new JWT with the updated `tid`.

---

## 3. Database Role Separation (`refundos` vs `refundos_app`)

PostgreSQL superusers and table owners can bypass RLS unless explicitly constrained. To ensure RLS is enforced at the database layer:

| Role | Env Variable | Privileges | Purpose |
|---|---|---|---|
| `refundos` | `DATABASE_MIGRATION_URL` | Table owner / DDL privileges | Used **only** by Alembic migrations (`alembic upgrade head`) to create/alter tables, roles, grants, and RLS policies. |
| `refundos_app` | `DATABASE_URL` | `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS LOGIN` | Used by the FastAPI application and integration tests at runtime. Cannot bypass RLS. |

---

## 4. PostgreSQL Row-Level Security (RLS)

### Policy & Fail-Closed Default
- Tenant-owned tables (`tenant_memberships`, `audit_logs`, and future commerce/refund tables) have both `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` enabled.
- The RLS policy checks:
  ```sql
  tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  ```
- When `app.current_tenant_id` is unset or empty, `NULLIF(..., '')` evaluates to `NULL`, and `tenant_id = NULL` evaluates to false—denying all rows by default (fail-closed).

### Transaction-Local Context Binding
- Application code binds tenant context per database transaction using:
  ```sql
  SELECT set_config('app.current_tenant_id', :tenant_id, true);
  ```
- Because the third argument is `true` (`is_local = true`), the setting is scoped strictly to the current transaction and automatically cleared on commit/rollback, preventing tenant context leakage across pooled `asyncpg` connections.

### Narrowly Scoped Pre-Tenant `SECURITY DEFINER` Functions
Certain operations must occur before a tenant context is selected (creating a new tenant, listing all tenants a user belongs to, or verifying a user's membership when switching tenants). Rather than granting `BYPASSRLS` to `refundos_app`, Alembic migration `0002_phase1_multitenancy_rls` defines narrowly scoped `SECURITY DEFINER` functions with `SET search_path = public, pg_temp`:
- `create_tenant_with_owner` — Atomically creates a tenant and its initial active `owner` membership.
- `list_user_memberships` — Returns memberships belonging to the authenticated `user_id`.
- `get_user_membership_for_tenant` — Verifies a specific `(user_id, tenant_id)` membership for tenant switching.

---

## 5. Local Development & Migration Commands

1. **Ensure `.env` has Phase 1 variables** (see [environment setup](../README.md#environment-setup)):
   - `DATABASE_URL` pointing to `refundos_app`
   - `DATABASE_MIGRATION_URL` pointing to `refundos`
   - `AUTH_TOKEN_SECRET` (>= 32 characters, local-dev placeholder)

2. **Start PostgreSQL and Redis:**
   ```bash
   docker compose up -d --wait postgres redis
   ```

3. **Run Alembic migrations (uses `DATABASE_MIGRATION_URL`):**
   ```bash
   set -a && source .env && set +a
   uv run alembic upgrade head
   ```

4. **Start the FastAPI server (uses `DATABASE_URL` as `refundos_app`):**
   ```bash
   set -a && source .env && set +a
   uv run uvicorn refundos_api.main:get_app --factory --reload --host 0.0.0.0 --port 8000
   ```

5. **Run tests:**
   ```bash
   # Unit & security tests
   uv run pytest tests/unit tests/security -v

   # Live PostgreSQL RLS & Redis integration tests (uses refundos_app)
   set -a && source .env && set +a
   uv run pytest tests/integration -v
   ```
