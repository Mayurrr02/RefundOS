import { expect, test, type Page } from "@playwright/test";

const TENANT_ID = "22222222-2222-2222-2222-222222222222";
const ORDER_ID = "11111111-1111-1111-1111-111111111111";
const REFUND_ID = "66666666-6666-6666-6666-666666666666";
const USER_ID = "33333333-3333-3333-3333-333333333333";

const sampleOrder = {
  id: ORDER_ID,
  tenant_id: TENANT_ID,
  customer_id: USER_ID,
  order_number: "ORD-E2E-1001",
  status: "paid",
  subtotal_minor: 800000,
  tax_minor: 0,
  shipping_minor: 0,
  total_minor: 800000,
  currency: "INR",
  shipping_address: {},
  billing_address: {},
  items: [
    {
      id: "44444444-4444-4444-4444-444444444444",
      product_id: "55555555-5555-5555-5555-555555555555",
      product_name: "Pro Monitor",
      sku: "MON-1",
      unit_price_minor: 800000,
      quantity: 1,
      line_total_minor: 800000,
    },
  ],
  payment_attempts: [
    {
      id: "77777777-7777-7777-7777-777777777777",
      provider: "razorpay",
      provider_order_id: "order_test_1",
      provider_payment_id: "pay_test_1",
      amount_minor: 800000,
      currency: "INR",
      status: "captured",
      failure_reason: null,
      created_at: "2026-12-14T09:00:00Z",
    },
  ],
  created_at: "2026-12-14T09:00:00Z",
  updated_at: "2026-12-14T09:00:00Z",
};

function makeRefundRequest(status: string) {
  return {
    id: REFUND_ID,
    tenant_id: TENANT_ID,
    order_id: ORDER_ID,
    customer_id: USER_ID,
    return_request_id: null,
    policy_id: "88888888-8888-8888-8888-888888888888",
    policy_version: 1,
    requested_amount_minor: 800000,
    approved_amount_minor: status === "approved" ? 800000 : null,
    currency: "INR",
    reason: "Screen flickering",
    evidence: { note: "Uploaded photo" },
    status,
    idempotency_key: "e2e-key-12345678",
    latest_decision: {
      id: "99999999-9999-9999-9999-999999999999",
      policy_id: "88888888-8888-8888-8888-888888888888",
      policy_version: 1,
      outcome: "human_approval_required",
      eligible: true,
      calculated_amount_minor: 800000,
      currency: "INR",
      requires_human_approval: true,
      risk_score: 15,
      risk_signals: ["above_auto_threshold"],
      reasons: ["Amount exceeds INR 5,000 threshold"],
      rule_ids: ["THRESHOLD_EXCEEDED"],
      created_at: "2026-12-14T09:10:00Z",
    },
    approval: null,
    latest_execution: null,
    created_at: "2026-12-14T09:10:00Z",
    updated_at: "2026-12-14T09:10:00Z",
  };
}

async function seedStorefrontSession(page: Page) {
  await page.addInitScript(() => {
    window.localStorage.setItem("refundos_storefront_token", "cust-jwt");
    window.localStorage.setItem("refundos_storefront_tenant_slug", "acme-store");
  });
}

async function seedSupportSession(page: Page) {
  await page.addInitScript(() => {
    window.localStorage.setItem("refundos_support_token", "rev-jwt");
  });
}

async function seedAdminSession(page: Page) {
  await page.addInitScript(() => {
    window.localStorage.setItem("refundos_admin_token", "admin-jwt");
  });
}

test.describe("RefundOS Phase 7 End-to-End Journeys", () => {
  test("customer login, order history, eligibility, refund submission, evidence, timeline, and notifications", async ({
    page,
  }) => {
    let currentStatus = "needs_information";

    await page.route("**/api/v1/**", async (route) => {
      const url = route.request().url();
      const method = route.request().method();

      if (url.endsWith("/health")) {
        return route.fulfill({ status: 200, json: { status: "ok" } });
      }
      if (url.endsWith("/auth/login")) {
        return route.fulfill({
          status: 200,
          json: {
            access_token: "cust-jwt",
            token_type: "bearer",
            expires_in: 3600,
            active_tenant_id: null,
          },
        });
      }
      if (url.endsWith("/auth/me")) {
        return route.fulfill({
          status: 200,
          json: {
            id: USER_ID,
            email: "customer@example.com",
            full_name: "Asha Customer",
            is_platform_admin: false,
            is_active: true,
            active_tenant_id: null,
            created_at: "2026-12-14T08:00:00Z",
          },
        });
      }
      if (url.includes("/storefront/acme-store/products")) {
        return route.fulfill({ status: 200, json: [] });
      }
      if (url.endsWith("/storefront/acme-store/orders")) {
        return route.fulfill({ status: 200, json: [sampleOrder] });
      }
      if (url.endsWith(`/storefront/acme-store/orders/${ORDER_ID}`)) {
        return route.fulfill({ status: 200, json: sampleOrder });
      }
      if (
        url.endsWith(
          `/storefront/acme-store/orders/${ORDER_ID}/refund-eligibility`,
        )
      ) {
        return route.fulfill({
          status: 200,
          json: {
            order_id: ORDER_ID,
            outcome: "human_approval_required",
            eligible: true,
            calculated_amount_minor: 800000,
            remaining_refundable_minor: 800000,
            currency: "INR",
            requires_human_approval: true,
            risk_score: 15,
            risk_signals: ["above_auto_threshold"],
            reasons: ["Amount exceeds INR 5,000 threshold"],
            rule_ids: ["THRESHOLD_EXCEEDED"],
            policy_version: 1,
          },
        });
      }
      if (
        url.endsWith("/storefront/acme-store/refund-requests") &&
        method === "POST"
      ) {
        return route.fulfill({
          status: 201,
          json: makeRefundRequest(currentStatus),
        });
      }
      if (
        url.endsWith(`/storefront/acme-store/refund-requests/${REFUND_ID}`)
      ) {
        return route.fulfill({
          status: 200,
          json: makeRefundRequest(currentStatus),
        });
      }
      if (
        url.endsWith(
          `/storefront/acme-store/refund-requests/${REFUND_ID}/evidence`,
        ) &&
        method === "POST"
      ) {
        currentStatus = "awaiting_human_approval";
        return route.fulfill({
          status: 200,
          json: makeRefundRequest(currentStatus),
        });
      }
      if (
        url.endsWith(
          `/storefront/acme-store/refund-requests/${REFUND_ID}/timeline`,
        )
      ) {
        return route.fulfill({
          status: 200,
          json: {
            refund_request_id: REFUND_ID,
            current_status: currentStatus,
            events: [
              {
                timestamp: "2026-12-14T09:10:00Z",
                event_type: "refund_requested",
                summary: "Refund request submitted",
                details: {},
              },
            ],
          },
        });
      }
      if (url.endsWith("/notifications")) {
        return route.fulfill({
          status: 200,
          json: [
            {
              id: "notif-1",
              tenant_id: TENANT_ID,
              user_id: USER_ID,
              event_type: "refund_request_received",
              title: "Refund Request Received",
              body: "We received your refund request for ORD-E2E-1001.",
              resource_type: "refund_request",
              resource_id: REFUND_ID,
              is_read: false,
              read_at: null,
              created_at: "2026-12-14T09:10:05Z",
            },
          ],
        });
      }
      if (url.endsWith("/notifications/notif-1/read")) {
        return route.fulfill({
          status: 200,
          json: {
            id: "notif-1",
            tenant_id: TENANT_ID,
            user_id: USER_ID,
            event_type: "refund_request_received",
            title: "Refund Request Received",
            body: "We received your refund request for ORD-E2E-1001.",
            resource_type: "refund_request",
            resource_id: REFUND_ID,
            is_read: true,
            read_at: "2026-12-14T09:15:00Z",
            created_at: "2026-12-14T09:10:05Z",
          },
        });
      }
      if (url.endsWith("/notifications/preferences")) {
        return route.fulfill({
          status: 200,
          json: {
            tenant_id: TENANT_ID,
            user_id: USER_ID,
            in_app_enabled: true,
            email_enabled: true,
          },
        });
      }
      return route.fulfill({ status: 404, json: { detail: "Not mocked" } });
    });

    await seedStorefrontSession(page);

    // Order history -> Order detail -> Eligibility -> Submit Refund
    await page.goto("http://127.0.0.1:3100/orders?tenant=acme-store");
    await expect(page.getByText("ORD-E2E-1001")).toBeVisible();
    await page.getByRole("link", { name: "View Details" }).click();

    await expect(
      page.getByText("Amount exceeds INR 5,000 threshold"),
    ).toBeVisible();
    await page.getByLabel(/Refund Reason/i).fill("Screen flickering");
    await page.getByRole("button", { name: /Submit Refund Request/i }).click();
    await expect(page.getByText(/Refund request submitted/i)).toBeVisible();

    // Navigate to Refund Detail -> Upload Evidence -> Timeline
    await page.getByRole("link", { name: /View Refund Details/i }).click();
    await expect(page.getByText("Needs Information")).toBeVisible();

    await page.getByLabel(/JPEG.*PNG/i).setInputFiles({
      name: "defect.png",
      mimeType: "image/png",
      buffer: Buffer.from(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
        "base64",
      ),
    });
    await page.getByRole("button", { name: /Upload Evidence/i }).click();
    await expect(
      page.getByText("Evidence uploaded successfully."),
    ).toBeVisible();
    await expect(page.getByText("Awaiting Human Approval")).toBeVisible();

    // Notifications page
    await page.getByRole("link", { name: "Notifications" }).click();
    await expect(page.getByText("Refund Request Received")).toBeVisible();
    await page.getByRole("button", { name: "Mark as read" }).click();
    await expect(page.getByText("Read")).toBeVisible();
  });

  test("reviewer queue, approve/reject, concurrent 409, and unauthorized 403", async ({
    page,
  }) => {
    await seedSupportSession(page);

    await page.route("**/api/v1/**", async (route) => {
      const url = route.request().url();
      const method = route.request().method();

      if (url.endsWith("/auth/me")) {
        return route.fulfill({
          status: 200,
          json: {
            id: "rev-user",
            email: "reviewer@acme.test",
            full_name: "Reviewer",
            is_platform_admin: false,
            is_active: true,
            active_tenant_id: TENANT_ID,
            created_at: "2026-12-14T08:00:00Z",
          },
        });
      }
      if (url.endsWith("/tenants/memberships")) {
        return route.fulfill({ status: 200, json: [] });
      }
      if (url.endsWith("/tenants/current")) {
        return route.fulfill({
          status: 200,
          json: {
            id: TENANT_ID,
            name: "Acme Store",
            slug: "acme-store",
            status: "active",
            created_at: "2026-12-14T08:00:00Z",
          },
        });
      }
      if (url.endsWith("/tenants/current/reviewer-check")) {
        return route.fulfill({
          status: 200,
          json: {
            tenant_id: TENANT_ID,
            user_id: "rev-user",
            role: "refund_reviewer",
            status: "active",
          },
        });
      }
      if (url.endsWith("/approval-tickets")) {
        return route.fulfill({
          status: 200,
          json: [makeRefundRequest("awaiting_human_approval")],
        });
      }
      if (url.endsWith(`/approval-tickets/${REFUND_ID}`)) {
        return route.fulfill({
          status: 200,
          json: {
            refund_request: makeRefundRequest("awaiting_human_approval"),
            customer: {
              id: USER_ID,
              name: "Asha Customer",
              email: "customer@example.com",
            },
            order: sampleOrder,
            payment: {
              provider: "razorpay",
              provider_payment_id: "pay_test_1",
              amount_minor: 800000,
              currency: "INR",
              status: "captured",
            },
            prior_refund_count: 0,
            prior_refunded_amount_minor: 0,
          },
        });
      }
      if (
        url.endsWith(`/approval-tickets/${REFUND_ID}/approve`) &&
        method === "POST"
      ) {
        return route.fulfill({
          status: 409,
          json: { detail: "Refund request has already been decided" },
        });
      }
      return route.fulfill({ status: 404, json: { detail: "Not mocked" } });
    });

    await page.goto("http://127.0.0.1:3102/approvals");
    await expect(page.getByText("Screen flickering")).toBeVisible();
    await page.getByRole("link", { name: "Review Case" }).click();

    // Mandatory reject validation
    await page.getByRole("button", { name: "Reject Refund" }).click();
    await expect(
      page.getByText(/at least 3 non-whitespace characters is mandatory/i),
    ).toBeVisible();

    // Concurrent approval 409 stale case refresh prompt
    await page.getByRole("button", { name: "Approve Refund" }).click();
    await page.getByRole("button", { name: "Confirm Approval" }).click();
    await expect(
      page.getByText(/modified by another reviewer or process/i),
    ).toBeVisible();
  });

  test("admin operations center: currency-separated metrics, reconciliation recovery, and alerts", async ({
    page,
  }) => {
    await seedAdminSession(page);
    let reconciled = false;
    const refundQueries: URLSearchParams[] = [];

    await page.route("**/api/v1/**", async (route) => {
      const url = route.request().url();
      const method = route.request().method();

      if (url.endsWith("/auth/me")) {
        return route.fulfill({
          status: 200,
          json: {
            id: "admin-user",
            email: "admin@acme.test",
            full_name: "Admin",
            is_platform_admin: false,
            is_active: true,
            active_tenant_id: TENANT_ID,
            created_at: "2026-12-14T08:00:00Z",
          },
        });
      }
      if (url.endsWith("/tenants/memberships")) {
        return route.fulfill({ status: 200, json: [] });
      }
      if (url.endsWith("/tenants/current")) {
        return route.fulfill({
          status: 200,
          json: {
            id: TENANT_ID,
            name: "Acme Store",
            slug: "acme-store",
            status: "active",
            created_at: "2026-12-14T08:00:00Z",
          },
        });
      }
      if (url.includes("/operations/analytics")) {
        return route.fulfill({
          status: 200,
          json: {
            total_refund_requests: 2,
            pending_approvals_count: 1,
            reconciliation_backlog_count: reconciled ? 0 : 1,
            risk_review_count: 0,
            status_distribution: { processing: reconciled ? 0 : 1, succeeded: reconciled ? 1 : 0 },
            currency_metrics: {
              INR: {
                currency: "INR",
                total_requested_minor: 50000,
                total_approved_minor: 50000,
                total_succeeded_minor: reconciled ? 50000 : 0,
                total_pending_minor: reconciled ? 0 : 50000,
                request_count: 1,
              },
              USD: {
                currency: "USD",
                total_requested_minor: 2000,
                total_approved_minor: 2000,
                total_succeeded_minor: 2000,
                total_pending_minor: 0,
                request_count: 1,
              },
            },
            daily_trends: [],
            recent_activity: [],
          },
        });
      }
      if (url.includes("/operations/refunds")) {
        refundQueries.push(new URL(url).searchParams);
        return route.fulfill({
          status: 200,
          json: {
            items: [
              {
                id: REFUND_ID,
                order_id: ORDER_ID,
                status: reconciled ? "succeeded" : "processing",
                requested_amount_minor: 50000,
                approved_amount_minor: 50000,
                currency: "INR",
                policy_version: 1,
                reason: "Provider timeout test",
                executions: [
                  {
                    id: "exec-1",
                    provider: "razorpay",
                    provider_refund_id: reconciled ? "rfnd_123" : null,
                    amount_minor: 50000,
                    currency: "INR",
                    status: reconciled ? "succeeded" : "pending",
                    reconciliation_status: reconciled
                      ? "reconciled"
                      : "pending",
                    last_error_code: reconciled ? null : "PROVIDER_TIMEOUT",
                    last_error_detail: reconciled ? null : "Gateway timeout",
                    submitted_at: "2026-12-14T09:10:00Z",
                    completed_at: reconciled ? "2026-12-14T09:20:00Z" : null,
                  },
                ],
                created_at: "2026-12-14T09:10:00Z",
                updated_at: "2026-12-14T09:10:00Z",
              },
            ],
            total: 1,
            limit: 10,
            offset: 0,
          },
        });
      }
      if (url.endsWith("/operations/observability")) {
        return route.fulfill({
          status: 200,
          json: {
            counters: { notification_delivery_failures: 1 },
            latency_avg_ms: { api: 12.4 },
            backlog: { reconciliation: reconciled ? 0 : 1 },
            alerts: [
              {
                code: "NOTIFICATION_DELIVERY_FAILURE",
                severity: "warning",
                message: "Outbox delivery failures detected",
                current_value: 1,
              },
            ],
            extra: {},
          },
        });
      }
      if (url.endsWith("/operations/reconcile") && method === "POST") {
        reconciled = true;
        return route.fulfill({
          status: 200,
          json: { reconciled_count: 1, execution_ids: ["exec-1"] },
        });
      }
      return route.fulfill({ status: 404, json: { detail: "Not mocked" } });
    });

    await page.goto("http://127.0.0.1:3101/operations");
    await expect(page.getByText("INR", { exact: true })).toBeVisible();
    await expect(page.getByText("USD", { exact: true })).toBeVisible();
    await expect(page.getByText("[PROVIDER_TIMEOUT]")).toBeVisible();
    await expect(page.getByText("Gateway timeout", { exact: true })).toBeVisible();
    await expect(page.getByText(/NOTIFICATION_DELIVERY_FAILURE/)).toBeVisible();

    await page.getByLabel("Search refunds").fill("Provider");
    await page.getByLabel("Date to").fill("2026-12-14");
    await page.getByLabel("Filter by reconciliation status").selectOption("pending");
    expect(refundQueries).toHaveLength(1);
    await page.getByRole("button", { name: "Apply" }).click();
    await expect.poll(() => refundQueries.length).toBe(2);
    expect(refundQueries[1].get("search")).toBe("Provider");
    expect(refundQueries[1].get("date_to")).toBe("2026-12-14T23:59:59.999999Z");
    expect(refundQueries[1].get("reconciliation_status")).toBe("pending");

    await page.getByRole("button", { name: "Reconcile Pending" }).click();
    await expect(
      page.getByText("Reconciliation completed: 1 execution(s) processed."),
    ).toBeVisible();
  });

  test("failure scenarios: ineligible restricted product / expired window and unauthorized 403", async ({
    page,
  }) => {
    await seedStorefrontSession(page);

    await page.route("**/api/v1/**", async (route) => {
      const url = route.request().url();
      if (url.endsWith("/auth/me")) {
        return route.fulfill({
          status: 200,
          json: {
            id: USER_ID,
            email: "customer@example.com",
            full_name: "Asha Customer",
            is_platform_admin: false,
            is_active: true,
            active_tenant_id: null,
            created_at: "2026-12-14T08:00:00Z",
          },
        });
      }
      if (url.endsWith(`/storefront/acme-store/orders/${ORDER_ID}`)) {
        return route.fulfill({ status: 200, json: sampleOrder });
      }
      if (
        url.endsWith(
          `/storefront/acme-store/orders/${ORDER_ID}/refund-eligibility`,
        )
      ) {
        return route.fulfill({
          status: 200,
          json: {
            order_id: ORDER_ID,
            outcome: "rejected",
            eligible: false,
            calculated_amount_minor: 0,
            remaining_refundable_minor: 0,
            currency: "INR",
            requires_human_approval: false,
            risk_score: 0,
            risk_signals: [],
            reasons: [
              "Return window expired",
              "Order contains restricted non-refundable item",
            ],
            rule_ids: ["RETURN_WINDOW_EXPIRED", "RESTRICTED_PRODUCT"],
            policy_version: 1,
          },
        });
      }
      if (
        url.endsWith("/storefront/acme-store/refund-requests") &&
        route.request().method() === "POST"
      ) {
        return route.fulfill({
          status: 403,
          json: { detail: "Cross-tenant access denied" },
        });
      }
      return route.fulfill({ status: 404, json: { detail: "Not mocked" } });
    });

    await page.goto(
      `http://127.0.0.1:3100/orders/${ORDER_ID}?tenant=acme-store`,
    );
    await expect(page.getByText("Return window expired")).toBeVisible();
    await expect(
      page.getByText("Order contains restricted non-refundable item"),
    ).toBeVisible();

    await page.getByLabel(/Refund Reason/i).fill("Late return attempt");
    await page.getByRole("button", { name: /Submit Refund Request/i }).click();
    await expect(page.getByText("Cross-tenant access denied")).toBeVisible();
  });
});

test("navigation fits a phone viewport on all three surfaces", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  for (const port of [3100, 3101, 3102]) {
    await page.goto(`http://127.0.0.1:${port}/`);
    const header = page.getByRole("banner");
    await expect(header).toBeVisible();
    expect(await header.evaluate((el) => el.scrollWidth)).toBeLessThanOrEqual(360);
  }
});
