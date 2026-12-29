# MCP Server Integration (Phase 4)

This document describes the Phase 4 FastMCP server (`services/mcp-server/refundos_mcp/`) for RefundOS.

> **Scope Note:** The MCP server is a narrowly scoped, authenticated tool boundary for agents. It delegates to existing `refundos_api`, `refundos_database`, and `refundos_policy_engine` services and never replaces FastAPI domain authorization or executes financial refunds directly.

---

## 1. Architecture

- **Package:** `services/mcp-server/refundos_mcp/` (registered in root `pyproject.toml`)
- **Framework:** `fastmcp>=2.2.0,<4.0.0` (`fastmcp==3.4.15` locked in `uv.lock`)
- **Entrypoint:** `create_mcp_server` / `main` via `python -m refundos_mcp.server`
- **Delegation (`service.py`):** Consumes existing `refundos_api`, `refundos_database`, and `refundos_policy_engine` services and models. It does not duplicate business rules or call payment providers directly.

---

## 2. Tool Catalog (12 Tools Across 8 Groups)

| Group | Tool | Access / Role | Purpose |
|---|---|---|---|
| 1. Orders & payment info | `list_orders` | Customer (own) / Staff (`owner`, `admin`, `refund_reviewer`) | List orders within the authenticated tenant |
| 1. Orders & payment info | `get_order_details` | Customer (own) / Staff | Retrieve order, line items, and safe payment summary |
| 2. Refund eligibility | `check_refund_eligibility` | Customer (own) / Staff | Read-only deterministic policy eligibility & calculation preview |
| 3. Refund requests | `create_refund_request` | Customer (own) / Staff | Create a refund request and run deterministic evaluation |
| 3. Refund requests | `get_refund_request_status` | Customer (own) / Staff | Read current refund request status & decision summary |
| 4. Return requests | `create_return_request` | Customer (own) / Staff | Submit a return request for eligible order items |
| 4. Return requests | `get_return_request` | Customer (own) / Staff | Retrieve return request details |
| 5. Evidence & info | `submit_refund_information` | Customer (own) / Staff | Submit requested evidence/information for a `needs_information` request |
| 6. Approval queue (read-only) | `list_pending_approvals` | Staff (`owner`, `admin`, `refund_reviewer` only) | List pending human approval / risk-review cases |
| 6. Approval queue (read-only) | `get_approval_case_details` | Staff (`owner`, `admin`, `refund_reviewer` only) | Inspect approval case facts and policy decision context |
| 7. Reviewer availability | `get_reviewer_availability` | Staff only | Query available reviewers in the tenant |
| 8. Refund timeline | `get_refund_timeline` | Customer (own) / Staff | Retrieve audit/execution timeline for a refund request |

> **Critical Boundary:** There are **no** `approve`, `reject`, or `execute_refund` MCP tools. Human approval decisions and payment execution remain strictly in FastAPI (`/api/v1/approval-tickets/*` and `execute_authorized_refund`).

---

## 3. Authentication

Implemented in `services/mcp-server/refundos_mcp/auth.py`:
- Every tool call requires an `Authorization: Bearer <jwt>` header.
- Tokens are verified server-side using `decode_access_token`, checked against Redis revocation (`is_token_revoked`), and matched to an active `User`.
- **Staff mode (JWT with `tid` claim):** Validates active `TenantMembership` via `get_user_membership_for_tenant`.
- **Customer storefront mode (JWT without `tid` + `X-Tenant-Slug` header):** Resolves active tenant via `resolve_active_tenant_by_slug` and matches the `Customer` record by `(tenant_id, email)`.
- Missing, malformed, expired, or revoked JWTs are rejected.

---

## 4. Tenant Isolation

- Every database transaction binds `set_tenant_rls_context(session, tenant_id)` using the non-owner `refundos_app` (`NOBYPASSRLS`) role.
- Customer-mode callers are additionally constrained to their own `Customer` record; cross-customer and cross-tenant reads/writes are denied.
- `tenant_id` and `customer_id` are **never** accepted from model tool arguments.

---

## 5. Input / Output Schemas

Defined in `services/mcp-server/refundos_mcp/schemas.py`:
- **Strict input validation (`extra="forbid"`):** All input models (`ListOrdersInput`, `OrderIdInput`, `CheckRefundEligibilityInput`, `CreateRefundRequestInput`, `RefundRequestIdInput`, `CreateReturnRequestInput`, `ReturnRequestIdInput`, `SubmitRefundInfoInput`, `EmptyInput`) forbid extra fields. Any model-supplied `tenant_id`, `customer_id`, or `authorized` field is immediately rejected.
- **Typed output models:** Return structured Pydantic responses with secrets, credentials, `password_hash`, and `RefundAuthorization` IDs/tokens excluded.

---

## 6. Error Handling

- Authentication, authorization, validation (`extra="forbid"`), and domain errors return structured MCP tool errors without leaking stack traces, internal SQL, or secrets.
- Duplicate refund requests and invalid state transitions are rejected by the underlying domain service and reported cleanly.

---

## 7. Security Boundaries

- **No financial execution or approval tools:** `list_pending_approvals` and `get_approval_case_details` are strictly read-only for `owner`, `admin`, and `refund_reviewer`.
- **No direct Razorpay calls:** MCP tools never invoke `RazorpayTestAdapter` or access `RAZORPAY_KEY_SECRET` / `RAZORPAY_WEBHOOK_SECRET`.
- **No authorization forging:** `RefundAuthorization` IDs and tokens are never returned in MCP tool outputs and cannot be passed as inputs.

---

## 8. Local Setup

1. Install dependencies (includes `fastmcp` and `refundos_mcp` workspace package):
   ```bash
   uv sync --all-extras
   ```
2. Ensure PostgreSQL, Redis, and `.env` are running and migrated (`uv run alembic upgrade head`).
3. Start the MCP server:
   ```bash
   set -a && source .env && set +a
   uv run python -m refundos_mcp.server
   ```

---

## 9. Testing Instructions

```bash
# Type-check including services/mcp-server
uv run mypy apps/api packages services/mcp-server

# Run Phase 4 MCP unit, integration, and security tests
set -a && source .env && set +a
uv run pytest tests/unit/test_phase4_mcp.py tests/integration/test_phase4_mcp_integration.py tests/security/test_phase4_mcp_security.py -v

# Run full test suite (Phases 0-4)
uv run pytest -v
```

---

## 10. Known Limitations

- **Agent orchestration (Phase 5):** LangGraph workflows that invoke these MCP tools are scheduled for Phase 5 (`services/agent-engine` remains a documented placeholder).
- **Human approval UI/actions:** Approval and rejection actions remain on the FastAPI `/api/v1/approval-tickets` endpoints and are intentionally excluded from MCP.
