import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { apiFetch } from "@/lib/api";
import type { RefundRequestResponse } from "@/lib/types";
import { useRefundSync } from "@/lib/useRefundSync";

vi.mock("@/lib/api", () => ({ apiFetch: vi.fn(), ApiError: Error }));
const pending = {
  id: "pending", status: "processing",
  latest_execution: { provider: "razorpay", provider_refund_id: "rfnd_1", reconciliation_status: "pending" },
} as RefundRequestResponse;

afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); });

it("checks only existing refunds and stops when the provider confirms the result", async () => {
  vi.useFakeTimers();
  const reload = vi.fn();
  const api = vi.mocked(apiFetch);
  api.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ status: "succeeded" });
  const { rerender } = renderHook((rows: RefundRequestResponse[]) =>
    useRefundSync(rows, "shop", "session", reload),
    { initialProps: [pending, { ...pending, status: "approved" }, { ...pending, latest_execution: null }] },
  );
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(api).toHaveBeenCalledOnce();
  expect(api).toHaveBeenCalledWith("/api/v1/storefront/shop/refund-requests/pending/sync",
    expect.objectContaining({ method: "POST", token: "session" }));
  expect(reload).not.toHaveBeenCalled();
  await act(() => vi.advanceTimersByTimeAsync(30_000));
  expect(reload).toHaveBeenCalledOnce();
  rerender([{ ...pending, status: "succeeded" }]);
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(api).toHaveBeenCalledTimes(2);
});
