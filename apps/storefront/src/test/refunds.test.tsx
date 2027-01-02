import { RefundProgress } from "@/components/RefundProgress";
import type { RefundRequestResponse } from "@/lib/types";
import { currencyInput } from "../../../../packages/ui/money";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OrderRefundPanel } from "@/components/OrderRefundPanel";
import { RefundStatusBadge } from "@/components/RefundStatusBadge";
import {
  MAX_EVIDENCE_SIZE_BYTES,
  formatMoney,
  validateEvidenceFile,
  type OrderResponse,
} from "@/lib/types";

const mockOrder: OrderResponse = {
  id: "11111111-1111-1111-1111-111111111111",
  tenant_id: "22222222-2222-2222-2222-222222222222",
  customer_id: "33333333-3333-3333-3333-333333333333",
  order_number: "ORD-1001",
  status: "paid",
  subtotal_minor: 100000,
  tax_minor: 18000,
  shipping_minor: 0,
  total_minor: 118000,
  currency: "INR",
  shipping_address: {},
  billing_address: {},
  items: [
    {
      id: "44444444-4444-4444-4444-444444444444",
      product_id: "55555555-5555-5555-5555-555555555555",
      product_name: "Ergonomic Keyboard",
      sku: "KB-1",
      unit_price_minor: 100000,
      quantity: 1,
      line_total_minor: 100000,
    },
  ],
  payment_attempts: [],
  created_at: "2026-12-14T10:00:00Z",
  updated_at: "2026-12-14T10:00:00Z",
};

describe("Storefront Phase 6 components and validation", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("validates evidence file MIME type and 5 MB size limit", () => {
    const emptyFile = new File([], "empty.png", { type: "image/png" });
    expect(validateEvidenceFile(emptyFile)).toMatch(/must not be empty/i);

    const badType = new File(["hello"], "script.txt", { type: "text/plain" });
    expect(validateEvidenceFile(badType)).toMatch(/unsupported file type/i);

    const oversized = new File(["x"], "huge.pdf", { type: "application/pdf" });
    Object.defineProperty(oversized, "size", {
      value: MAX_EVIDENCE_SIZE_BYTES + 1,
    });
    expect(validateEvidenceFile(oversized)).toMatch(/exceeds the 5 MB/i);

    const validPng = new File(["pngbytes"], "receipt.png", {
      type: "image/png",
    });
    expect(validateEvidenceFile(validPng)).toBeNull();
  });

  it("renders distinct labels for all refund lifecycle statuses", () => {
    const { rerender } = render(<RefundStatusBadge status="needs_information" />);
    expect(screen.getByText("Needs Information")).toBeInTheDocument();

    rerender(<RefundStatusBadge status="awaiting_human_approval" />);
    expect(screen.getByText("Awaiting Human Approval")).toBeInTheDocument();

    rerender(<RefundStatusBadge status="succeeded" />);
    expect(screen.getByText("Succeeded")).toBeInTheDocument();
  });

  it.each([
    ["INR", "", null],
    ["INR", "1", 100],
    ["USD", "50", 5000],
    ["USD", "1", 100],
    ["USD", "1.15", 115],
    ["JPY", "1234", 1234],
    ["KWD", "1.234", 1234],
  ] as const)("submits a %s refund for '%s'", async (currency, input, expected) => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            order_id: mockOrder.id,
            outcome: "auto_approve",
            eligible: true,
            calculated_amount_minor: 118000,
            remaining_refundable_minor: 118000,
            currency,
            requires_human_approval: false,
            risk_score: 0,
            risk_signals: [],
            reasons: ["Order is within 30-day return window"],
            rule_ids: ["ELIGIBLE_RETURN_WINDOW"],
            policy_version: 1,
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: "66666666-6666-6666-6666-666666666666",
            tenant_id: mockOrder.tenant_id,
            order_id: mockOrder.id,
            customer_id: mockOrder.customer_id,
            return_request_id: null,
            policy_id: "77777777-7777-7777-7777-777777777777",
            policy_version: 1,
            requested_amount_minor: null,
            approved_amount_minor: 118000,
            currency,
            reason: "Damaged on arrival",
            evidence: {},
            status: "approved",
            idempotency_key: "key-12345678",
            latest_decision: null,
            approval: null,
            latest_execution: null,
            created_at: "2026-12-14T10:05:00Z",
            updated_at: "2026-12-14T10:05:00Z",
          }),
          { status: 201 },
        ),
      );

    render(
      <OrderRefundPanel
        tenantSlug="acme-store"
        token="test-jwt"
        order={{ ...mockOrder, currency }}
      />,
    );

    await waitFor(() => {
      expect(
        screen.getByText(/Order is within 30-day return window/i),
      ).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(`Requested Amount in ${currency}`, { exact: false }), {
      target: { value: input },
    });
    if (input === "50") expect(screen.getByText(/requesting \$50.00 of \$1,180.00/)).toBeVisible();
    const reasonInput = screen.getByLabelText(/Refund Reason/i);
    fireEvent.change(reasonInput, { target: { value: "Damaged on arrival" } });
    fireEvent.click(
      screen.getByRole("button", { name: /Submit Refund Request/i }),
    );

    await waitFor(() => {
      expect(
        screen.getByText(/Refund request submitted/i),
      ).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toMatchObject({
      currency,
      requested_amount_minor: expected,
    });
  });
});

it.each(["INR", "USD"])("round-trips product prices in %s", (currency) => {
  const money = currencyInput(currency);
  expect(money.toMinor("1")).toBe(100);
  expect(money.fromMinor(115)).toBe("1.15");
  expect(money.toMinor(money.fromMinor(115))).toBe(115);
  expect(money.toMinor("1.001")).toBeNull();
  expect(money.toMinor("-1")).toBeNull();
});

it("uses each currency's minor units and a separate MP4 upload limit", () => {
  for (const [currency,major] of [["JPY",1234],["USD",12.34],["KWD",1.234]] as const) {
    expect(formatMoney(1234,currency)).toBe(new Intl.NumberFormat(undefined,{style:"currency",currency}).format(major));
  }
  const video = {type:"video/mp4",size:25*1024*1024};
  expect(validateEvidenceFile(video as File)).toBeNull();
  expect(validateEvidenceFile({...video,size:video.size+1} as File)).toContain("25 MB");
});

it("distinguishes unpaid policy decisions from reviewer decisions", () => {
  const refund = {
    status: "rejected", currency: "USD",
    latest_decision: { rule_ids: ["order_state_check"], reasons: ["Order in status 'pending_payment' is not eligible for refund"] },
  } as RefundRequestResponse;
  const { rerender } = render(<RefundProgress refund={refund} />);
  expect(screen.getByText(/hasn't been paid/)).toBeVisible();
  expect(screen.queryByText(/reviewer/i)).toBeNull();
  rerender(<RefundProgress refund={{ ...refund, approval: { decision: "rejected" } as RefundRequestResponse["approval"] }} />);
  expect(screen.getByText(/reviewer declined/i)).toBeVisible();
  cleanup();
});
