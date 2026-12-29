# Transactional Outbox & Notifications (Phase 7)

This document describes the Phase 7 transactional outbox, notification delivery worker, and in-app/email notification preferences for RefundOS.

---

## 1. Data Model & PostgreSQL RLS (`0005_phase7_notifications_rls.py`)

Defined in `packages/database/refundos_database/models/notification.py`:
- **`NotificationOutbox` (`notification_outbox`):**
  - `event_type`: `refund_request_received | additional_info_requested | refund_approved | refund_rejected | refund_executed | reconciliation_pending | reviewer_approval_requested`
  - `channel`: `in_app | email`
  - `idempotency_key`: unique per tenant (prevents duplicate notifications on transaction retries)
  - `payload`: redacted JSONB (no secrets or raw PII tokens)
  - `rendered_subject`, `rendered_body`: HTML-escaped template output
  - `status`: `pending | delivered | failed | dead_letter`
  - `attempts`, `max_attempts` (default `5`), `next_attempt_at`, `delivered_at`, `last_error`
- **`InAppNotification` (`in_app_notifications`):**
  - Stores user-visible notifications (`id`, `tenant_id`, `user_id`, `event_type`, `title`, `body`, `resource_type`, `resource_id`, `is_read`, `read_at`, `created_at`).
- **`NotificationPreference` (`notification_preferences`):**
  - Unique `(tenant_id, user_id)` controlling `in_app_enabled` and `email_enabled`.

All 3 tables include `TenantScopedMixin`, `tenant_scoped_fk(...)`, and `ENABLE` + `FORCE ROW LEVEL SECURITY` for `refundos_app`.

---

## 2. Transactional Outbox & Worker (`services/notifications.py`)

- **Transactional Enqueue (`enqueue_notification`):** Called **inside** the same database transaction as refund lifecycle transitions (create, `needs_information`, approve, reject, execute, `reconciliation_pending`). If the transaction rolls back, no notification is emitted.
- **Template Safety & Redaction:** All user-supplied fields are HTML-escaped before rendering; secrets, tokens, and sensitive payment fields are redacted from `payload`.
- **Delivery Worker (`process_notification_outbox`):**
  - Claims due pending rows using `FOR UPDATE SKIP LOCKED` for safe concurrent workers.
  - Delivers in-app rows to `in_app_notifications` and email rows via the `EmailTransport` protocol (`LoggingEmailTransport` in local dev/test).
  - Applies bounded retries (`max_attempts = 5`) with exponential backoff, transitioning exhausted entries to `dead_letter`.

---

## 3. Notification API & Frontend UI

- **Authentication:** Accepts either a tenant-scoped JWT (`tid` claim) or a customer JWT + `X-Tenant-Slug` header.
- **Endpoints:**
  - `GET /api/v1/notifications` — List user's in-app notifications in the tenant
  - `POST /api/v1/notifications/{notification_id}/read` — Mark notification as read
  - `GET /api/v1/notifications/preferences` — Read `in_app_enabled` / `email_enabled` preferences
  - `PUT /api/v1/notifications/preferences` — Update preferences
  - `POST /api/v1/operations/notifications/dispatch` — Admin-triggered outbox dispatch (`OutboxDispatchResponse`)
- **UI:** Available at `/notifications` in both `apps/storefront` (port `3000`) and `apps/support` (port `3002`).

## SMTP configuration

Set `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `SMTP_FROM` to enable authenticated SMTP with implicit TLS. The default `SMTP_PORT` is 465. The server certificate must validate against the system trust store.

Tests always simulate delivery. Development simulates delivery when no host is set. In staging and production, missing SMTP configuration causes email deliveries to enter the retry process. In-app notifications can still be delivered. Configure the provider before dispatching real email.
