import { apiFetch } from "./api";
import type { OrderResponse } from "./types";

export interface PaymentMode {
  payment_provider: string;
  razorpay_key_id: string | null;
}

interface CheckoutResult {
  razorpay_payment_id: string;
  razorpay_order_id: string;
  razorpay_signature: string;
}

interface CheckoutOptions {
  key: string;
  order_id: string;
  amount: number;
  currency: string;
  name: string;
  description: string;
  handler: (result: CheckoutResult) => void;
  modal: { ondismiss: () => void };
  retry: { enabled: false };
}

type Checkout = new (options: CheckoutOptions) => {
  open(): void;
  on(event: "payment.failed", handler: () => void): void;
};

declare global {
  interface Window {
    Razorpay?: Checkout;
  }
}

let loading: Promise<Checkout> | undefined;

function loadCheckout(): Promise<Checkout> {
  if (window.Razorpay) return Promise.resolve(window.Razorpay);
  if (loading) return loading;
  loading = new Promise<Checkout>((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => {
      clearTimeout(timeout);
      script.remove();
      loading = undefined;
      reject(new Error("Razorpay Checkout unavailable"));
    };
    const timeout = setTimeout(fail, 15000);
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.onload = () => {
      clearTimeout(timeout);
      if (window.Razorpay) resolve(window.Razorpay);
      else fail();
    };
    script.onerror = fail;
    document.head.appendChild(script);
  });
  return loading;
}

export function payableAttempt(order: OrderResponse) {
  if (order.status !== "pending_payment" || order.payment_attempts.length !== 1) return;
  const [attempt] = order.payment_attempts;
  if (
    attempt.provider === "razorpay" &&
    attempt.status === "pending" &&
    !attempt.provider_payment_id &&
    attempt.provider_order_id?.startsWith("order_") &&
    attempt.amount_minor === order.total_minor &&
    attempt.amount_minor > 0 &&
    attempt.currency === order.currency
  ) return attempt;
}

export const messages = {
  dismissed: "Checkout closed. You can pay for this order when ready.",
  failed: "Payment failed. Refresh the order before trying again.",
  unavailable: "Could not open Razorpay. Check your connection and try again.",
  verifying: "Payment submitted. Waiting for Razorpay to confirm capture.",
  uncertain: "Could not verify payment. Refresh the status before trying again.",
};

export type Outcome = keyof typeof messages;

export async function pay(
  order: OrderResponse,
  mode: PaymentMode,
  tenant: string,
  token: string,
): Promise<Outcome> {
  const attempt = payableAttempt(order);
  const key = mode.razorpay_key_id;
  const orderId = attempt?.provider_order_id;
  if (!attempt || !orderId || mode.payment_provider !== "razorpay" || !key?.startsWith("rzp_test_")) {
    return "unavailable";
  }

  try {
    const Razorpay = await loadCheckout();
    const result = await new Promise<CheckoutResult | "dismissed" | "failed">((resolve) => {
      const checkout = new Razorpay({
        key,
        order_id: orderId,
        amount: attempt.amount_minor,
        currency: attempt.currency,
        name: "RefundOS",
        description: order.order_number,
        retry: { enabled: false },
        handler: resolve,
        modal: { ondismiss: () => resolve("dismissed") },
      });
      checkout.on("payment.failed", () => resolve("failed"));
      checkout.open();
    });
    if (typeof result === "string") return result;

    try {
      const { verified } = await apiFetch<{ verified: boolean }>(
        `/api/v1/storefront/${encodeURIComponent(tenant)}/orders/${order.id}/verify-payment`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            razorpay_order_id: result.razorpay_order_id,
            razorpay_payment_id: result.razorpay_payment_id,
            razorpay_signature: result.razorpay_signature,
          }),
        },
      );
      return verified ? "verifying" : "uncertain";
    } catch {
      return "uncertain";
    }
  } catch {
    return "unavailable";
  }
}
