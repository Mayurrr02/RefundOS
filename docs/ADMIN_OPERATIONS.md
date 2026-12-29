# Admin Operations & Analytics (`apps/admin`, Phase 7)

This document describes the Phase 7 Tenant Admin Analytics, Refund Operations Center, and reconciliation workflows in `apps/admin` (port `3001`) and `/api/v1/operations/...`.

---

## 1. Access Control

- All `/api/v1/operations/*` endpoints require a validated tenant-scoped JWT with **`owner`** or **`admin`** role (`refundos_app` `NOBYPASSRLS` with `set_tenant_rls_context`).
- Storefront customers, unauthenticated callers, and `refund_reviewer` users are denied (`403` / `401`).

---

## 2. Admin Operations UI (`apps/admin/operations`, port `3001`)

- Accessible via the `Operations` navigation link in `apps/admin`.
- **Overview & Currency-Separated Analytics:**
  - Displays `total_refund_requests`, `pending_approvals_count`, `reconciliation_backlog_count`, `risk_review_count`, `status_distribution`, `daily_trends`, and `recent_activity`.
  - **Strict Currency Separation:** Monetary totals are grouped in `currency_metrics: dict[str, ...]` (`total_requested_minor`, `total_approved_minor`, `total_succeeded_minor`, `total_pending_minor`, `request_count`). Amounts are **never** summed across currencies.
  - Supports `date_from` / `date_to` filtering and CSV export (`refundos-analytics.csv`).
- **Refund Operations Center:**
  - Paginated search & filter (`status`, `reconciliation_status`, `search`, `date_from`, `date_to`, `limit`, `offset`) showing execution history and redacted provider errors.
  - **Safe Reconciliation:** "Reconcile Pending" triggers `POST /api/v1/operations/reconcile`, which runs `reconcile_pending_refund_executions` against the payment provider adapter—never blindly retrying refund creation.
- **Observability & Alerts Panel:**
  - Polls `GET /api/v1/operations/observability` to display live counters, average latency, backlog counts, and operational alerts.

---

## 3. Operations API Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/operations/analytics` | Currency-separated analytics, trends, status distribution, and recent activity |
| `GET /api/v1/operations/analytics/export` | Redacted CSV download (`refundos-analytics.csv`) |
| `GET /api/v1/operations/refunds` | Paginated refund & execution search with redacted provider errors |
| `POST /api/v1/operations/reconcile` | Safe reconciliation of pending/timeout `RefundExecution` records |
| `POST /api/v1/operations/notifications/dispatch` | Manually trigger `process_notification_outbox` for pending notifications |
| `GET /api/v1/operations/observability` | JSON metrics counters, latency averages, backlog, and evaluated alerts |
