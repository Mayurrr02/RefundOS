# Commerce & Sandbox Payments (Phase 2)

This document describes the Phase 2 commerce foundation and sandbox payment architecture for RefundOS.

> **Scope Note:** Phase 2 covers tenant product catalogs, customer auto-provisioning, carts, idempotent checkout, orders, and Razorpay test-mode payment/webhook handling. Return requests, refund requests, deterministic refund policy evaluation, and refund execution are scheduled for Phase 3.

---

## 1. Storefront Tenant Resolution & Customer Provisioning

### Public Storefront Resolution
- Storefront routes are scoped under `/api/v1/storefront/{tenant_slug}/...`.
- Public catalog endpoints (`GET /products`, `GET /products/{product_id}`) resolve the active tenant via the `SECURITY DEFINER` PostgreSQL function `resolve_active_tenant_by_slug(p_slug)` and bind `set_tenant_rls_context(session, tenant_id)` in the same transaction.

### Customer Auto-Provisioning (No `TenantMembership`)
- Authenticated storefront endpoints (`/cart`, `/cart/items`, `/checkout`, `/orders`) require an authenticated user (`get_current_user`).
- When an authenticated user interacts with a tenant's storefront, the backend auto-provisions a `Customer` record scoped to `(tenant_id, email)` if one does not already exist.
- Auto-provisioning a `Customer` **never** creates a `TenantMembership`, keeping storefront shoppers isolated from internal tenant staff/reviewer roles.

---

## 2. Product Catalog & Inventory Reservation

### Admin / Owner Product Management
- `GET /api/v1/products`, `POST /api/v1/products`, `GET /api/v1/products/{product_id}`, `PATCH /api/v1/products/{product_id}` require a tenant-scoped JWT with `owner` or `admin` role.
- Prices are stored in **integer minor currency units** (`price_minor >= 0`, default `INR` paise). Binary floating-point arithmetic is never used for money.

### Checkout Inventory Locking (`SELECT ... FOR UPDATE`)
- At `POST /api/v1/storefront/{tenant_slug}/checkout`, product rows for the cart items are locked in **deterministic UUID order** using `SELECT ... FOR UPDATE` to prevent deadlocks and overselling under concurrent checkouts.
- Stock (`stock_quantity`) is decremented **only when payment order initiation succeeds**.
- If payment provider initiation fails, the `Order` is recorded with status `payment_failed` and product stock is **not** decremented.

---

## 3. Server-Authoritative Pricing & Order Lifecycle

### Tax & Shipping Calculation
All monetary amounts are computed server-side from database product prices using integer minor-unit arithmetic:
- `subtotal_minor`: sum of `unit_price_minor * quantity` across line items
- `tax_minor`: `(subtotal_minor * 18) // 100` (18% GST)
- `shipping_minor`: `0` when `subtotal_minor >= 100000` (INR 1,000) or `0`, otherwise `5000` (INR 50)
- `total_minor`: `subtotal_minor + tax_minor + shipping_minor`

### Idempotent Checkout & Order States
- `POST /api/v1/storefront/{tenant_slug}/checkout` requires an `idempotency_key` (unique per `(tenant_id, idempotency_key)`) and returns `{order, payment, replayed}`.
- Order statuses follow an explicit state machine: `pending_payment`, `paid`, `payment_failed`, `cancelled`, `fulfilled`.
- Tenant staff (`owner`, `admin`, `refund_reviewer`) can inspect tenant-scoped orders via `GET /api/v1/orders` and `GET /api/v1/orders/{order_id}`.

---

## 4. Razorpay Test-Mode Adapter & Webhook Security

### Test-Mode Guardrails
- Payment operations go through the `PaymentProviderAdapter` interface, implemented initially by `RazorpayTestAdapter`.
- Both `Settings` and `RazorpayTestAdapter` **reject `rzp_live_` keys** to prevent accidental use of live credentials in development or tests.
- Provider secrets (`RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) are never logged or returned to clients.

### Webhook Verification & RLS Resolution
- Endpoint: `POST /api/v1/webhooks/payments/razorpay`
- **Signature verification:** Validates `X-Razorpay-Signature` using HMAC-SHA256 against `RAZORPAY_WEBHOOK_SECRET`.
- **Idempotency:** Persists `WebhookEvent` keyed by `(provider, provider_event_id)` (derived from `X-Razorpay-Event-Id` or payload `id`) via `SECURITY DEFINER` function `record_or_get_webhook_event(...)`.
- **Tenant & target resolution:** Resolves the owning tenant and `PaymentAttempt` via `SECURITY DEFINER` function `resolve_webhook_payment_target(p_provider, p_provider_order_id, p_provider_payment_id)` before binding `set_tenant_rls_context(session, tenant_id)` in the transaction.
- **Duplicate / out-of-order safety:** Duplicate or out-of-order webhook deliveries do not regress terminal `PaymentAttempt` or `Order` states.

---

## 5. PostgreSQL RLS Coverage (Phase 2)

Migration `0003_phase2_commerce_rls.py` enables and forces Row-Level Security (`ENABLE` + `FORCE ROW LEVEL SECURITY`) on all Phase 2 tables:
- `products`, `customers`, `carts`, `cart_items`, `orders`, `order_items`, `payment_attempts`, `webhook_events`
- Enforced against the non-owner `refundos_app` (`NOBYPASSRLS`) role using `tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid`.
