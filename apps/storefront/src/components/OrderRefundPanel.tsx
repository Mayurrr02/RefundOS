"use client";

import { currencyInput } from "../../../../packages/ui/money";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { apiFetch, ApiError } from "@/lib/api";
import {
  formatMoney,
  type OrderResponse,
  type RefundEligibilityResponse,
  type RefundRequestResponse,
  type ReturnResponse,
} from "@/lib/types";

interface OrderRefundPanelProps {
  tenantSlug: string;
  token: string;
  order: OrderResponse;
}

function makeIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `ref-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function OrderRefundPanel({
  tenantSlug,
  token,
  order,
}: OrderRefundPanelProps) {
  const [eligibility, setEligibility] =
    useState<RefundEligibilityResponse | null>(null);
  const [eligibilityLoading, setEligibilityLoading] = useState(true);
  const [eligibilityError, setEligibilityError] = useState<string | null>(null);

  const [activeForm, setActiveForm] = useState<"refund" | "return">("refund");
  const [refundReason, setRefundReason] = useState("");
  const money = currencyInput(order.currency);
  const [requestedAmount, setRequestedAmount] = useState("");
  const preview = requestedAmount.trim() ? money.toMinor(requestedAmount.trim()) : null;
  const returnable = ["paid", "fulfilled"].includes(order.status);
  const [idempotencyKey] = useState(makeIdempotencyKey);
  const [submittingRefund, setSubmittingRefund] = useState(false);
  const [createdRefund, setCreatedRefund] =
    useState<RefundRequestResponse | null>(null);

  const [returnReason, setReturnReason] = useState("");
  const [selectedItemId, setSelectedItemId] = useState(
    order.items[0]?.id ?? "",
  );
  const [returnQty, setReturnQty] = useState(1);
  const [submittingReturn, setSubmittingReturn] = useState(false);
  const [createdReturn, setCreatedReturn] = useState<ReturnResponse | null>(
    null,
  );

  const [actionError, setActionError] = useState<string | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);

  useEffect(() => {
    let cancelled = false;
    apiFetch<RefundEligibilityResponse>(
      `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/orders/${encodeURIComponent(order.id)}/refund-eligibility`,
      { token },
    )
      .then((data) => {
        if (!cancelled) {
          setEligibility(data);
          setEligibilityLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          if (err instanceof ApiError && err.status === 401) {
            setSessionExpired(true);
          }
          setEligibilityError(
            err instanceof ApiError
              ? err.message
              : "Failed to check refund eligibility",
          );
          setEligibilityLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [tenantSlug, token, order.id]);

  const handleCreateRefund = async (e: FormEvent) => {
    e.preventDefault();
    if (submittingRefund) return;
    const trimmedReason = refundReason.trim();
    if (trimmedReason.length < 3) {
      setActionError("Please enter a refund reason (at least 3 characters).");
      return;
    }

    let amountMinor: number | null = null;
    if (requestedAmount.trim()) {
      const parsed = money.toMinor(requestedAmount.trim());
      if (parsed === null || parsed <= 0) {
        setActionError(`Enter a positive amount in ${order.currency}.`);
        return;
      }
      amountMinor = parsed;
    }

    setSubmittingRefund(true);
    setActionError(null);
    try {
      const res = await apiFetch<RefundRequestResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/refund-requests`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            order_id: order.id,
            return_request_id: createdReturn?.id ?? null,
            requested_amount_minor: amountMinor,
            currency: order.currency,
            reason: trimmedReason,
            idempotency_key: idempotencyKey,
          }),
        },
      );
      setCreatedRefund(res);
      setRefundReason("");
      setRequestedAmount("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSessionExpired(true);
      }
      setActionError(
        err instanceof ApiError ? err.message : "Failed to submit refund",
      );
    } finally {
      setSubmittingRefund(false);
    }
  };

  const handleCreateReturn = async (e: FormEvent) => {
    e.preventDefault();
    if (submittingReturn) return;
    const trimmedReason = returnReason.trim();
    if (trimmedReason.length < 3) {
      setActionError("Please enter a return reason (at least 3 characters).");
      return;
    }
    if (!selectedItemId) {
      setActionError("Please select an order item to return.");
      return;
    }

    setSubmittingReturn(true);
    setActionError(null);
    try {
      const res = await apiFetch<ReturnResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/returns`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            order_id: order.id,
            reason: trimmedReason,
            items: [{ order_item_id: selectedItemId, quantity: returnQty }],
          }),
        },
      );
      setCreatedReturn(res);
      setReturnReason("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSessionExpired(true);
      }
      setActionError(
        err instanceof ApiError ? err.message : "Failed to submit return",
      );
    } finally {
      setSubmittingReturn(false);
    }
  };

  const tenantQuery = `?tenant=${encodeURIComponent(tenantSlug)}`;

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            Returns &amp; Refund Eligibility
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Check the available amount and how your request will be reviewed.
          </p>
        </div>
        {eligibility ? (
          <span
            className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
              eligibility.eligible
                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                : "border-red-200 bg-red-50 text-red-700"
            }`}
          >
            {eligibility.eligible ? "Eligible" : "Ineligible"} ·{" "}
            {eligibility.outcome.replaceAll("_", " ")}
          </span>
        ) : null}
      </div>

      {sessionExpired ? (
        <div
          role="alert"
          className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
        >
          Your session has expired.{" "}
          <Link href={`/${tenantQuery}`} className="font-semibold underline">
            Sign in again on the Catalog page
          </Link>{" "}
          to continue.
        </div>
      ) : null}

      {eligibilityLoading ? (
        <p className="text-xs text-slate-500">Checking refund eligibility...</p>
      ) : eligibilityError ? (
        <p className="text-xs text-red-600">{eligibilityError}</p>
      ) : eligibility ? (
        <div className="rounded-md border border-slate-200 bg-slate-50 p-4 text-xs space-y-2">
          <div className="flex flex-wrap gap-6">
            <div>
              <span className="text-slate-500">Calculated Refundable:</span>{" "}
              <span className="font-mono font-semibold text-slate-900">
                {formatMoney(
                  eligibility.calculated_amount_minor,
                  eligibility.currency,
                )}
              </span>
            </div>
            <div>
              <span className="text-slate-500">Remaining Cap:</span>{" "}
              <span className="font-mono font-semibold text-slate-900">
                {formatMoney(
                  eligibility.remaining_refundable_minor,
                  eligibility.currency,
                )}
              </span>
            </div>
            <div>
              <span className="text-slate-500">Review Mode:</span>{" "}
              <span className="font-medium text-slate-800">
                {eligibility.requires_human_approval
                  ? "Human approval required"
                  : "Automatic review"}
              </span>
            </div>
          </div>
          {eligibility.reasons.length > 0 ? (
            <ul className="list-disc pl-4 text-slate-600">
              {eligibility.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <div className="border-t border-slate-100 pt-4">
        <div className="flex gap-2 border-b border-slate-200 pb-3">
          <button
            type="button"
            onClick={() => {
              setActiveForm("refund");
              setActionError(null);
            }}
            className={`rounded-md px-3 py-1.5 text-xs font-medium ${
              activeForm === "refund"
                ? "bg-slate-900 text-white"
                : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            Request Refund
          </button>
          <button
            type="button"
            disabled={!returnable}
            title={returnable ? undefined : "Only paid or fulfilled orders can be returned."}
            onClick={() => {
              setActiveForm("return");
              setActionError(null);
            }}
            className={`rounded-md px-3 py-1.5 text-xs font-medium ${
              activeForm === "return"
                ? "bg-slate-900 text-white"
                : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            {returnable ? "Request Return" : "Returns unavailable"}
          </button>
        </div>

        <div aria-live="polite" className="mt-3 space-y-2">
          {createdReturn ? (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
              Return request submitted (ID:{" "}
              <span className="font-mono">{createdReturn.id}</span>, status:{" "}
              {createdReturn.status}).
            </div>
          ) : null}
          {createdRefund ? (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
              Refund request submitted (status: {createdRefund.status}).{" "}
              <Link
                href={`/refunds/${createdRefund.id}${tenantQuery}`}
                className="font-semibold underline"
              >
                View Refund Details &amp; Timeline →
              </Link>
            </div>
          ) : null}
          {actionError ? (
            <p className="text-xs font-medium text-red-600">{actionError}</p>
          ) : null}
        </div>

        {activeForm === "refund" ? (
          <form
            onSubmit={(e) => void handleCreateRefund(e)}
            className="mt-4 space-y-3"
          >
            <div>
              <label
                htmlFor="refund-reason"
                className="block text-xs font-medium text-slate-700"
              >
                Refund Reason
              </label>
              <textarea
                id="refund-reason"
                required
                minLength={3}
                rows={2}
                placeholder="Describe why you are requesting a refund"
                value={refundReason}
                onChange={(e) => setRefundReason(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
              />
            </div>
            <div>
              <label
                htmlFor="refund-amount"
                className="block text-xs font-medium text-slate-700"
              >
                Requested Amount in {order.currency} (optional — leave blank
                for full eligible amount)
              </label>
              <input
                id="refund-amount"
                type="number"
                min={money.step}
                step={money.step}
                placeholder={`Amount (${order.currency})`}
                value={requestedAmount}
                onChange={(e) => setRequestedAmount(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:w-72"
              />
              <p aria-live="polite" className="mt-2 text-sm text-slate-700">
                {preview !== null && preview > 0
                  ? "You're requesting " + formatMoney(preview, order.currency) + " of " + formatMoney(order.total_minor, order.currency) + "."
                  : null}
              </p>
            </div>
            <button
              type="submit"
              disabled={submittingRefund}
              className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {submittingRefund ? "Submitting..." : "Submit Refund Request"}
            </button>
          </form>
        ) : (
          <form
            onSubmit={(e) => void handleCreateReturn(e)}
            className="mt-4 space-y-3"
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="return-item"
                  className="block text-xs font-medium text-slate-700"
                >
                  Order Item
                </label>
                <select
                  id="return-item"
                  value={selectedItemId}
                  onChange={(e) => setSelectedItemId(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                >
                  {order.items.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.product_name} (qty {item.quantity})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label
                  htmlFor="return-qty"
                  className="block text-xs font-medium text-slate-700"
                >
                  Quantity to Return
                </label>
                <input
                  id="return-qty"
                  type="number"
                  min={1}
                  value={returnQty}
                  onChange={(e) =>
                    setReturnQty(Math.max(1, Number(e.target.value) || 1))
                  }
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                />
              </div>
            </div>
            <div>
              <label
                htmlFor="return-reason"
                className="block text-xs font-medium text-slate-700"
              >
                Return Reason
              </label>
              <textarea
                id="return-reason"
                required
                minLength={3}
                rows={2}
                placeholder="Describe the issue with the item"
                value={returnReason}
                onChange={(e) => setReturnReason(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
              />
            </div>
            <button
              type="submit"
              disabled={submittingReturn}
              className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {submittingReturn ? "Submitting..." : "Submit Return Request"}
            </button>
          </form>
        )}
      </div>
    </section>
  );
}
