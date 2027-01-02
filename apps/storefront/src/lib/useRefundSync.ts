import { useEffect } from "react";
import { apiFetch, ApiError } from "./api";
import type { RefundRequestResponse } from "./types";

export function useRefundSync(
  refunds: RefundRequestResponse[],
  tenant: string,
  token: string | null,
  reload: () => void,
) {
  const pending = refunds.filter((r) =>
    (r.status === "processing" || r.status === "reconciliation_required") &&
    r.latest_execution?.provider === "razorpay" &&
    r.latest_execution.provider_refund_id &&
    r.latest_execution.reconciliation_status === "pending"
  ).map((r) => r.id).join(",");

  useEffect(() => {
    if (!token || !tenant || !pending) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;

    // Sequential lookups keep long order histories from flooding the provider.
    async function check() {
      let changed = false;
      for (const id of pending.split(",")) {
        if (signal.aborted || document.hidden) break;
        try {
          const { status } = await apiFetch<{status: string}>(
            `/api/v1/storefront/${encodeURIComponent(tenant)}/refund-requests/${encodeURIComponent(id)}/sync`,
            { method: "POST", token, signal },
          );
          if (status === "succeeded" || status === "failed") changed = true;
        } catch (err) {
          if (signal.aborted || (err instanceof ApiError && err.status === 401)) return;
          // Keep the last known status on transient failures.
        }
      }
      if (signal.aborted) return;
      if (changed) reload();
      timer = setTimeout(check, 30_000);
    }
    void check();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [pending, tenant, token, reload]);
}
