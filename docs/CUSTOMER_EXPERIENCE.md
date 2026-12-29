# Customer Refund Experience (`apps/storefront`, Phase 6)

This document describes the Phase 6 customer-facing return, refund, evidence upload, and timeline experience in `apps/storefront` (port `3000`) and its backing `/api/v1/storefront/{tenant_slug}/...` endpoints.

---

## 1. Storefront Routes & Navigation

- **Header Navigation:** Includes a `Refunds` link to `/refunds`.
- **`/orders/[orderId]` (`OrderRefundPanel.tsx`):**
  - Displays a read-only deterministic eligibility preview (`GET /api/v1/storefront/{tenant_slug}/orders/{order_id}/refund-eligibility`).
  - Allows the customer to create a return request (`POST /returns`) and/or submit a refund request (`POST /refund-requests`) with an idempotency key.
- **`/refunds`:**
  - Lists the customer's return requests (`GET /returns`) and refund requests (`GET /refund-requests`).
- **`/refunds/[requestId]`:**
  - Displays full refund request details (`GET /refund-requests/{request_id}`) with `RefundStatusBadge.tsx` distinguishing all 10 lifecycle states (`submitted`, `needs_information`, `awaiting_human_approval`, `risk_review`, `approved`, `rejected`, `processing`, `succeeded`, `failed`, `cancelled`).
  - Displays the sanitized chronological timeline (`GET /refund-requests/{request_id}/timeline`).
  - Allows submitting missing information (`POST /refund-requests/{request_id}/information`) and uploading validated evidence (`POST /refund-requests/{request_id}/evidence`).
  - Allows cancelling eligible requests (`POST /refund-requests/{request_id}/cancel`) behind an accessible `role="dialog"` confirmation step.

---

## 2. Backend Storefront Endpoints (`/api/v1/storefront/{tenant_slug}/...`)

| Endpoint | Purpose |
|---|---|
| `GET /orders/{order_id}/refund-eligibility` | Read-only deterministic policy eligibility preview (`RefundEligibilityResponse`: `outcome`, `eligible`, `calculated_amount_minor`, `remaining_refundable_minor`, `currency`, `requires_human_approval`, `risk_score`, `risk_signals`, `reasons`, `rule_ids`, `policy_version`). No state mutation or authorization creation. |
| `GET /returns` | List the authenticated customer's return requests. |
| `POST /returns` | Create a return request for eligible order items. |
| `POST /refund-requests` | Submit a refund request (idempotent) and run deterministic evaluation. |
| `GET /refund-requests` | List the authenticated customer's refund requests. |
| `GET /refund-requests/{request_id}` | Retrieve refund request details. |
| `POST /refund-requests/{request_id}/information` | Submit missing text/information for `needs_information` requests. |
| `POST /refund-requests/{request_id}/evidence` | Upload evidence (`multipart/form-data`: `file` + optional `note`). |
| `GET /refund-requests/{request_id}/timeline` | Return sanitized chronological timeline (`RefundTimelineResponse`). Never exposes `RefundAuthorization` IDs or tokens. |
| `POST /refund-requests/{request_id}/cancel` | Cancel an eligible pending refund request. |

---

## 3. Evidence Upload Validation

Both the storefront client and the FastAPI backend validate evidence uploads:
- **Allowed MIME types:** `image/jpeg`, `image/png`, `image/webp`, `application/pdf`
- **File size:** Non-empty and `<= 5 MB`
- **Error handling:** Disallowed MIME types, empty files, or oversized files are rejected with HTTP `422`.
- **Storage & privacy:** Stores safe metadata and SHA-256 digest without exposing internal file paths or secrets. If the request is in `needs_information`, uploading evidence automatically triggers re-evaluation.

---

## 4. UX, Error Handling & Testing

- **UX & Accessibility:** Handles loading, empty, and error states; prevents duplicate submissions; prompts to refresh on `409 Conflict` (stale case data) and to sign in on `401 Unauthorized` (session expiry); uses semantic HTML, `label`/`htmlFor`, `aria-live`, and `role="dialog"` confirmation controls.
- **Tests:** `pnpm --filter @refundos/storefront test` (`apps/storefront/src/test/refunds.test.tsx`).
