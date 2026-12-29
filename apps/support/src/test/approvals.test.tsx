import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ApprovalCaseDetailPage from "@/app/approvals/[requestId]/page";
import ApprovalsQueuePage from "@/app/approvals/page";

vi.mock("next/navigation", () => ({
  usePathname: () => "/approvals",
  useParams: () => ({ requestId: "66666666-6666-6666-6666-666666666666" }),
}));

const mockSession = {
  token: "reviewer-jwt",
  user: {
    id: "99999999-9999-9999-9999-999999999999",
    email: "reviewer@acme.test",
    full_name: "Reviewer One",
    is_platform_admin: false,
    is_active: true,
    active_tenant_id: "22222222-2222-2222-2222-222222222222",
    created_at: "2026-12-14T09:00:00Z",
  },
  memberships: [],
  currentTenant: {
    id: "22222222-2222-2222-2222-222222222222",
    name: "Acme Store",
    slug: "acme-store",
    status: "active",
    created_at: "2026-12-14T09:00:00Z",
  },
  reviewerCheck: null,
  ready: true,
  handleAuthChange: vi.fn(),
  switchTenant: vi.fn(),
};

vi.mock("@/lib/useSupportSession", () => ({
  useSupportSession: () => mockSession,
}));

const sampleCaseDetail = {
  refund_request: {
    id: "66666666-6666-6666-6666-666666666666",
    tenant_id: "22222222-2222-2222-2222-222222222222",
    order_id: "11111111-1111-1111-1111-111111111111",
    customer_id: "33333333-3333-3333-3333-333333333333",
    return_request_id: null,
    policy_id: "77777777-7777-7777-7777-777777777777",
    policy_version: 1,
    requested_amount_minor: 800000,
    approved_amount_minor: null,
    currency: "INR",
    reason: "High value item defective",
    evidence: { photo: "uploaded" },
    status: "awaiting_human_approval",
    idempotency_key: "key-12345678",
    latest_decision: {
      id: "88888888-8888-8888-8888-888888888888",
      policy_id: "77777777-7777-7777-7777-777777777777",
      policy_version: 1,
      outcome: "human_approval_required",
      eligible: true,
      calculated_amount_minor: 800000,
      currency: "INR",
      requires_human_approval: true,
      risk_score: 20,
      risk_signals: ["above_auto_threshold"],
      reasons: ["Amount exceeds INR 5,000 threshold"],
      rule_ids: ["THRESHOLD_EXCEEDED"],
      created_at: "2026-12-14T10:05:00Z",
    },
    approval: null,
    latest_execution: null,
    created_at: "2026-12-14T10:05:00Z",
    updated_at: "2026-12-14T10:05:00Z",
  },
  customer: {
    id: "33333333-3333-3333-3333-333333333333",
    name: "Asha Rao",
    email: "asha@example.com",
  },
  order: {
    id: "11111111-1111-1111-1111-111111111111",
    order_number: "ORD-2002",
    status: "paid",
    subtotal_minor: 800000,
    tax_minor: 0,
    shipping_minor: 0,
    total_minor: 800000,
    currency: "INR",
    created_at: "2026-12-14T09:30:00Z",
    items: [],
  },
  payment: {
    provider: "razorpay",
    provider_payment_id: "pay_test_123",
    amount_minor: 800000,
    currency: "INR",
    status: "captured",
  },
  prior_refund_count: 0,
  prior_refunded_amount_minor: 0,
};

describe("Support Portal Phase 6 approval queue and case review", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders pending queue and switches to approval history", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify([sampleCaseDetail.refund_request]), {
          status: 200,
        }),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify([]), { status: 200 }));

    render(<ApprovalsQueuePage />);

    await waitFor(() => {
      expect(screen.getByText("High value item defective")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Approval History/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/No historical approval decisions yet/i),
      ).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("enforces mandatory rejection reason and confirms approval in accessible dialog", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(sampleCaseDetail), { status: 200 }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ...sampleCaseDetail.refund_request,
            status: "approved",
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ...sampleCaseDetail,
            refund_request: {
              ...sampleCaseDetail.refund_request,
              status: "approved",
            },
          }),
          { status: 200 },
        ),
      );

    render(<ApprovalCaseDetailPage />);

    await waitFor(() => {
      expect(screen.getByText(/ORD-2002/)).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Amount exceeds INR 5,000 threshold/),
    ).toBeInTheDocument();

    // Reject without reason must show validation error
    fireEvent.click(screen.getByRole("button", { name: /Reject Refund/i }));
    expect(
      screen.getByText(/at least 3 non-whitespace characters is mandatory/i),
    ).toBeInTheDocument();

    // Approve opens accessible confirmation dialog
    fireEvent.click(screen.getByRole("button", { name: /Approve Refund/i }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toHaveTextContent(/does not execute the payment directly/i);

    fireEvent.click(screen.getByRole("button", { name: /Confirm Approval/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/Authorization issued for separate backend execution/i),
      ).toBeInTheDocument();
    });
  });
});
