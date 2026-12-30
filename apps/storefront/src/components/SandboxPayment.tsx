import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { messages, pay, payableAttempt, type Outcome, type PaymentMode } from "@/lib/razorpay";
import type { OrderResponse } from "@/lib/types";

export function SandboxPayment({ order, token, tenant, initialOutcome, onRefresh }: {
  order: OrderResponse;
  token: string;
  tenant: string;
  initialOutcome: string | null;
  onRefresh: (order: OrderResponse) => void;
}) {
  const [outcome, setOutcome] = useState<Outcome | null>(
    initialOutcome && Object.hasOwn(messages, initialOutcome) ? initialOutcome as Outcome : null,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const path = `/api/v1/storefront/${encodeURIComponent(tenant)}/orders/${order.id}`;
  const waiting = outcome === "verifying" || !payableAttempt(order);
  const poll = waiting || outcome === "uncertain";

  useEffect(() => {
    if (!poll || busy) return;
    const controller = new AbortController();
    let remaining = 10;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const latest = await apiFetch<OrderResponse>(path, { token, signal: controller.signal });
        if (controller.signal.aborted) return;
        onRefresh(latest);
        setError(false);
        if (latest.status !== "pending_payment") return;
      } catch {
        if (controller.signal.aborted) return;
        setError(true);
      }
      if (--remaining > 0) timer = setTimeout(refresh, 3000);
    }
    timer = setTimeout(refresh, 2000);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [poll, busy, path, token, onRefresh]);

  async function update(open: boolean) {
    if (busy) return;
    setBusy(true);
    setError(false);
    try {
      const latest = await apiFetch<OrderResponse>(path, { token });
      onRefresh(latest);
      if (open && payableAttempt(latest)) {
        const mode = await apiFetch<PaymentMode>("/api/v1/status");
        const result = await pay(latest, mode, tenant, token);
        setOutcome(result);
        onRefresh(await apiFetch<OrderResponse>(path, { token }));
      } else if (outcome === "uncertain" && payableAttempt(latest)) {
        setOutcome(null);
      }
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-3 rounded-lg bg-amber-50 p-4 text-sm text-amber-950">
      <p role="status">
        {error ? "Could not check payment status. Refresh to retry."
          : waiting ? messages.verifying
          : outcome ? messages[outcome] : "This order is awaiting sandbox payment."}
      </p>
      <div className="flex gap-4">
        {!poll && (
          <button disabled={busy} onClick={() => void update(true)}
            className="rounded-md bg-slate-900 px-4 py-2 text-white disabled:opacity-50">
            Pay now
          </button>
        )}
        <button disabled={busy} onClick={() => void update(false)} className="underline">
          Refresh status
        </button>
      </div>
    </section>
  );
}
