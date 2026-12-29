# Human Approval & Reviewer Portal (`apps/support`, Phase 6)

This document describes the Phase 6 human reviewer approval queue, separation of duties, and decoupled execution boundary in `apps/support` (port `3002`) and `/api/v1/approval-tickets/...`.

---

## 1. Support Portal Routes (`apps/support`, port `3002`)

- **Header Navigation:** Includes an `Approvals` link to `/approvals`.
- **`/orders`:** Remains strictly **read-only** for order and payment visibility.
- **`/approvals`:**
  - **Pending Queue tab:** Lists awaiting-approval and risk-review tickets (`GET /api/v1/approval-tickets`).
  - **Approval History tab:** Lists previously decided tickets (`GET /api/v1/approval-tickets/history`).
- **`/approvals/[requestId]`:**
  - Displays full `ApprovalCaseDetailResponse` context (`GET /api/v1/approval-tickets/{request_id}`):
    - Customer summary (`id`, `name`, `email`)
    - Order, line items, and payment summary (`provider`, `provider_payment_id`, `amount_minor`, `currency`, `status`)
    - Requested & calculated refund amounts and currency
    - Deterministic policy explanation, `reason_codes`, and `risk_signals`
    - Uploaded evidence metadata and prior refund history (`prior_refund_count`, `prior_refunded_amount_minor`)
    - Reviewer identity and decision timestamps
  - **Approve action:** Accessible `role="dialog"` confirmation step noting that approval records authorization and does **not** execute payment directly.
  - **Reject action:** Enforces a **mandatory** rejection reason (`>= 3` non-whitespace characters) client-side and server-side.
  - Handles `409 Conflict` (stale/already-decided case refresh prompt) and `401 Unauthorized` (session expiry sign-in prompt).

---

## 2. Approval vs Execution Separation & Security Hardening

| Endpoint | Role | Behavior & Guarantees |
|---|---|---|
| `GET /api/v1/approval-tickets` | `owner`, `admin`, `refund_reviewer` | Lists pending approval / risk-review tickets in the authenticated tenant (`refundos_app` RLS). |
| `GET /api/v1/approval-tickets/history` | `owner`, `admin`, `refund_reviewer` | Lists decided approval tickets in the authenticated tenant. |
| `GET /api/v1/approval-tickets/{request_id}` | `owner`, `admin`, `refund_reviewer` | Returns `ApprovalCaseDetailResponse`. Never exposes `RefundAuthorization` IDs or tokens. |
| `POST /api/v1/approval-tickets/{request_id}/approve` | `owner`, `admin`, `refund_reviewer` | Locks row with `SELECT ... FOR UPDATE`, enforces separation of duties (`customer.user_id == actor_id` -> `403`), prevents duplicate/concurrent approvals (`409`), records `RefundApproval`, transitions `RefundRequest` to `approved`, issues one-time `RefundAuthorization`, writes `AuditLog`, and **does NOT execute the payment-provider refund inline**. |
| `POST /api/v1/approval-tickets/{request_id}/reject` | `owner`, `admin`, `refund_reviewer` | Requires mandatory `note` (`>= 3` non-whitespace chars -> `422` if missing/blank), transitions `RefundRequest` to `rejected`, writes `AuditLog`, and **never** executes payment. |
| `POST /api/v1/refund-requests/{request_id}/execute` | `owner`, `admin`, `refund_reviewer` | Separate execution boundary consuming the one-time `RefundAuthorization` via `execute_authorized_refund` (`SELECT ... FOR UPDATE` revalidation + `RazorpayTestAdapter.create_refund`). |

---

## 3. Testing

- **Backend tests:** `tests/unit/test_phase6_approval.py`, `tests/integration/test_phase6_customer_approval.py`, `tests/security/test_phase6_security.py`.
- **Frontend tests:** `pnpm --filter @refundos/support test` (`apps/support/src/test/approvals.test.tsx`).
