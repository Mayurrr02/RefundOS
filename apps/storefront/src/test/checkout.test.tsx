import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import CheckoutPage from "@/app/checkout/page";
import { SandboxPayment } from "@/components/SandboxPayment";
import { apiFetch } from "@/lib/api";
import { pay, payableAttempt } from "@/lib/razorpay";
import type { OrderResponse } from "@/lib/types";

const replace = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));
vi.mock("@/components/Header", () => ({ Header: () => null }));
vi.mock("@/lib/useStorefrontSession", () => ({
  useStorefrontSession: () => ({ tenantSlug: "shop", token: "session" }),
}));
vi.mock("@/lib/api", () => ({ apiFetch: vi.fn(), ApiError: Error }));
const api = vi.mocked(apiFetch);
const cart = { items: [{}], currency: "USD", subtotal_minor: 10000, tax_minor: 1000, shipping_minor: 500, total_minor: 11500 };
const mode = { payment_provider: "razorpay", razorpay_key_id: "rzp_test_public" };
const attempt = {
  provider: "razorpay", status: "pending", provider_order_id: "order_keyboard",
  amount_minor: 64000, currency: "INR", provider_payment_id: null,
};
const order = {
  status: "pending_payment", id: "local", order_number: "ORD-12",
  total_minor: 64000, currency: "INR", payment_attempts: [attempt],
} as OrderResponse;
const callback = {
  razorpay_order_id: "order_keyboard", razorpay_payment_id: "pay_123",
  razorpay_signature: "a".repeat(64),
};

function mockCheckout() {
  let options: ConstructorParameters<NonNullable<typeof window.Razorpay>>[0];
  let fail: () => void;
  const open = vi.fn();
  window.Razorpay = class {
    constructor(config: typeof options) { options = config; }
    open = open;
    on(_event: "payment.failed", handler: () => void) { fail = handler; }
  };
  return { open, options: () => options, fail: () => fail() };
}

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  delete window.Razorpay;
});

it("opens Checkout before navigating and sends the signed response to the order endpoint", async () => {
  const sdk = mockCheckout();
  api.mockResolvedValueOnce(mode).mockResolvedValueOnce(cart).mockResolvedValueOnce({ order }).mockResolvedValueOnce({ verified: true });
  render(<CheckoutPage />);
  await screen.findByPlaceholderText("Bengaluru");
  for (const input of screen.getAllByRole("textbox").slice(0, 3)) {
    fireEvent.change(input, { target: { value: "sample" } });
  }
  fireEvent.click(screen.getByText("Start sandbox payment"));
  await waitFor(() => expect(sdk.open).toHaveBeenCalledOnce());
  expect(replace).not.toHaveBeenCalled();
  expect(sdk.options()).toMatchObject({
    key: mode.razorpay_key_id, amount: 64000, currency: "INR", order_id: "order_keyboard",
  });
  sdk.options().handler(callback);
  sdk.options().modal.ondismiss();
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders/local?tenant=shop&checkout=verifying"));
  expect(api).toHaveBeenLastCalledWith("/api/v1/storefront/shop/orders/local/verify-payment", {
    token: "session", method: "POST", body: JSON.stringify(callback),
  });
});

it("keeps simulated checkout offline", async () => {
  const sdk = mockCheckout();
  api.mockResolvedValueOnce({ payment_provider: "demo" }).mockResolvedValueOnce(cart).mockResolvedValueOnce({
    order: { ...order, status: "paid" },
  });
  render(<CheckoutPage />);
  expect(await screen.findByText("$115.00")).toBeVisible();
  for (const price of ["$100.00", "$10.00", "$5.00"]) expect(screen.getByText(price)).toBeVisible();
  fireEvent.click(await screen.findByText("Place demo order"));
  expect(JSON.parse(String(api.mock.calls[2][1]?.body))).toMatchObject({expected_total_minor: 11500, expected_currency: "USD"});
  await waitFor(() => expect(replace).toHaveBeenCalledOnce());
  expect(sdk.open).not.toHaveBeenCalled();
});

it.each(["dismissed", "failed"] as const)("reuses the stored order when %s and refreshes", async (result) => {
  const sdk = mockCheckout();
  const refresh = vi.fn();
  api.mockResolvedValueOnce(order).mockResolvedValueOnce(mode).mockResolvedValueOnce(order)
    .mockResolvedValueOnce({ ...order, status: "paid" });
  render(<SandboxPayment order={order} tenant="shop" token="session" initialOutcome={null} onRefresh={refresh} />);
  fireEvent.click(screen.getByText("Pay now"));
  await waitFor(() => expect(sdk.open).toHaveBeenCalledOnce());
  expect(sdk.options().order_id).toBe("order_keyboard");
  if (result === "failed") sdk.fail();
  sdk.options().modal.ondismiss();
  await screen.findByText(result === "failed" ? /Payment failed/ : /Checkout closed/);
  fireEvent.click(screen.getByText("Refresh status"));
  await waitFor(() => expect(refresh).toHaveBeenLastCalledWith(expect.objectContaining({ status: "paid" })));
  expect(api.mock.calls.every(([path]) => !path.endsWith("/checkout"))).toBe(true);
});

it("does not reopen paid, authorized or submitted payments or accept live keys", async () => {
  const sdk = mockCheckout();
  expect(payableAttempt({ ...order, status: "paid" })).toBeUndefined();
  for (const change of [{ status: "authorized" }, { provider_payment_id: "pay_123" }, { provider: "demo" }]) {
    expect(payableAttempt({ ...order, payment_attempts: [{ ...order.payment_attempts[0], ...change }] })).toBeUndefined();
  }
  expect(await pay(order, { ...mode, razorpay_key_id: "rzp_live_invalid" }, "shop", "session")).toBe("unavailable");
  expect(sdk.open).not.toHaveBeenCalled();
});

it("keeps Pay now hidden while polling for webhook confirmation", async () => {
  vi.useFakeTimers();
  try {
    const refresh = vi.fn();
    const captured = { ...order, status: "paid" };
    api.mockResolvedValueOnce(order).mockResolvedValueOnce(captured);
    render(<SandboxPayment order={order} tenant="shop" token="session" initialOutcome="verifying" onRefresh={refresh} />);
    expect(screen.getByText(/Waiting for Razorpay/)).toBeVisible();
    expect(screen.queryByText("Pay now")).toBeNull();
    await vi.advanceTimersByTimeAsync(6000);
    expect(refresh).toHaveBeenLastCalledWith(captured);
    await vi.advanceTimersByTimeAsync(30000);
    expect(api).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
  }
});

it("reports script errors and allows a later retry", async () => {
  const result = pay(order, mode, "shop", "session");
  const script = document.querySelector('script[src="https://checkout.razorpay.com/v1/checkout.js"]');
  expect(script).toBeTruthy();
  fireEvent.error(script!);
  expect(await result).toBe("unavailable");
  expect(script).not.toBeInTheDocument();
  expect(api).not.toHaveBeenCalled();
});

it("keeps a failed signature check distinct from capture", async () => {
  const sdk = mockCheckout();
  api.mockRejectedValueOnce(new Error("invalid signature"));
  const result = pay(order, mode, "shop", "session");
  await waitFor(() => expect(sdk.open).toHaveBeenCalledOnce());
  sdk.options().handler(callback);
  expect(await result).toBe("uncertain");
});
