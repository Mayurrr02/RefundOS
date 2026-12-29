# Refund Domain, Policy Engine & Financial Execution (Phase 3)

This document describes the Phase 3 refund domain, deterministic policy engine, durable authorization boundary, and sandbox refund execution architecture for RefundOS.

> **Scope Note:** Phase 3 implements the deterministic refund domain and backend APIs. LangGraph agent orchestration (Phase 5) and FastMCP tools (Phase 4) remain outside Phase 3 scope; deterministic application code—never an LLM—evaluates policy and authorizes financial operations.

---

## 1. Data Model & PostgreSQL RLS

Defined in `packages/database/refundos_database/models/refund.py` and migrated in `0004_phase3_refund_domain_rls.py`:

| Table | Purpose | Key Constraints |
|---|---|---|
| `refund_policies` | Versioned per-tenant refund rules | Partial unique index `ix_refund_policies_single_active` on `(tenant_id) WHERE is_active = true`. Default `auto_refund_threshold_minor = 500000` (INR 5,000), `return_window_days = 30`. Auto-created as v1 on `create_tenant_with_owner` and seeded for existing tenants. |
| `return_requests` | Customer return requests (`requested\|approved\|rejected\|cancelled`) | Scoped to `(tenant_id, order_id, customer_id)` |
| `return_request_items` | Per-item return quantities | Enforces `quantity <= purchased - previously_returned` |
| `refund_requests` | Refund lifecycle record | Stores `policy_id`, `policy_version`, `idempotency_key` |
| `refund_decision_records` | Immutable deterministic evaluation snapshot | Captures policy inputs, risk score/signals, and decision outcome |
| `refund_approvals` | Durable human reviewer decision | Unique `(tenant_id, refund_request_id)`, bound to `reviewer_membership_id` in the same tenant |
| `refund_authorizations` | One-time execution authorization | 15-minute TTL, `active\|consumed\|expired\|revoked`, nullable `approval_id` |
| `refund_executions` | Durable provider execution & reconciliation ledger | `idempotency_key = "refund:{refund_request_id}"`, `reconciliation_status`: `not_needed\|pending\|reconciled\|discrepancy` |

All 8 tables include `TenantScopedMixin`, `tenant_scoped_fk(...)`, and `ENABLE` + `FORCE ROW LEVEL SECURITY` for the non-owner `refundos_app` (`NOBYPASSRLS`) role.

---

## 2. State Machines

### `RefundRequest` (`REFUND_REQUEST_TRANSITIONS`)
```text
submitted
  ├──> needs_information
  ├──> awaiting_human_approval
  ├──> risk_review
  ├──> approved
  ├──> rejected
  └──> cancelled
approved / awaiting_human_approval / risk_review
  ├──> processing ──> succeeded | failed | reconciliation_required
  └──> reconciliation_required ──> succeeded | failed
```

### `ReturnRequest`
- `requested` | `approved` | `rejected` | `cancelled`

### `RefundAuthorization` & `RefundExecution`
- `RefundAuthorization`: `active` -> `consumed` | `expired` | `revoked`
- `RefundExecution`: `submitted` | `processing` | `succeeded` | `failed` | `reconciliation_required`

---

## 3. Deterministic Policy Engine

Implemented in `packages/policy-engine/refundos_policy_engine/refund_policy.py` with **zero LLM dependencies** and **integer minor-unit math only**:

- **Eligibility & Validation Checks:**
  - Tenant and customer order ownership
  - Explicit currency matching (never compares amounts across currencies)
  - No duplicate active refund request
  - Order state (`paid` or `fulfilled`) and captured payment verification
  - Return window (`return_window_days`)
  - Item/quantity bounds (`<= purchased - previously_returned`) and restricted products
  - Partial refund rules and remaining refundable balance cap
  - Evidence completeness
- **Deterministic Risk Signals:**
  - Evaluates `inconsistent_evidence`, `frequent_refund_requester`, `high_prior_refund_ratio`, and `concurrent_pending_refund`.
  - Routes to `risk_review` when `risk_score >= 50`. High-risk or ambiguous cases **never** auto-execute.
- **Outcomes & Threshold:**
  - `auto_approved` (when eligible, low-risk, and `<= auto_refund_threshold_minor`, default 500,000 paise / INR 5,000)
  - `awaiting_human_approval` (when eligible and `> auto_refund_threshold_minor`)
  - `needs_information`
  - `rejected`
  - `risk_review`

---

## 4. Durable Authorization Boundary & Reconciliation

Implemented in `apps/api/refundos_api/services/refunds.py` and `apps/api/refundos_api/payments/`:

- **Execution Revalidation (`execute_authorized_refund`):**
  - Inside a `SELECT ... FOR UPDATE` transaction locking `RefundRequest`, `RefundAuthorization`, and `PaymentAttempt`, the backend revalidates:
    1. Tenant ownership and request state
    2. Captured payment status and remaining refundable balance
    3. Exact authorized amount and currency
    4. Durable `RefundDecisionRecord` and human `RefundApproval` (if required)
    5. Unused, unexpired `RefundAuthorization`
  - Only after all checks pass does it invoke `RazorpayTestAdapter.create_refund` using the stable idempotency key `refund:{refund_request_id}`.
- **Timeout & Restart-Safe Reconciliation:**
  - Provider timeouts (`PaymentProviderTimeoutError`) mark the execution `reconciliation_required` with `reconciliation_status = 'pending'`.
  - `reconcile_pending_refund_executions` queries `RazorpayTestAdapter.fetch_refund_status` to reconcile uncertain outcomes without blindly retrying with a new idempotency key.
  - `RazorpayTestAdapter` rejects `rzp_live_*` keys.
  - All critical transitions and financial operations emit `AuditLog` records.

---

## 5. API Endpoints (`/api/v1`)

### Customer Storefront (`/api/v1/storefront/{tenant_slug}/...`)
- `POST /returns` — Submit a return request
- `POST /refund-requests` — Submit a refund request (triggers deterministic policy evaluation)
- `GET /refund-requests` — List customer's refund requests
- `GET /refund-requests/{request_id}` — Refund request detail
- `POST /refund-requests/{request_id}/information` — Provide requested evidence/information
- `POST /refund-requests/{request_id}/cancel` — Cancel an eligible pending refund request

### Tenant Admin (`/api/v1`)
- `GET /refund-policies` — View current/versioned tenant refund policies
- `PUT /refund-policies` — Create a new active policy version (preserves historical versions)
- `GET /refund-requests` — List tenant refund requests
- `GET /refund-requests/{request_id}` — Tenant refund request detail

### Reviewer (`/api/v1/approval-tickets`)
- `GET /approval-tickets` — List pending approval/risk-review tickets for the tenant
- `GET /approval-tickets/history` — View reviewed ticket history
- `GET /approval-tickets/{request_id}` — Ticket detail with decision context
- `POST /approval-tickets/{request_id}/approve` — Record durable approval and trigger authorized execution (reviewer cannot alter amount)
- `POST /approval-tickets/{request_id}/reject` — Reject request (never executes a payment)
