"use client";

import { useRefundSync } from "@/lib/useRefundSync";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { RefundStatusBadge } from "@/components/RefundStatusBadge";
import { apiFetch, ApiError } from "@/lib/api";
import {
  formatMoney,
  type RefundRequestResponse,
  type ReturnResponse,
} from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

export default function RefundsListPage() {
  const { token, tenantSlug, ready } = useStorefrontSession();
  const [refunds, setRefunds] = useState<RefundRequestResponse[]>([]);
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((n) => n + 1), []);
  useRefundSync(refunds, tenantSlug, token, reload);
  const [returns, setReturns] = useState<ReturnResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);

  useEffect(() => {
    if (!ready) return;
    if (!tenantSlug || !token) {
      Promise.resolve().then(() => setLoading(false));
      return;
    }

    let cancelled = false;
    Promise.all([
      apiFetch<RefundRequestResponse[]>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/refund-requests`,
        { token },
      ),
      apiFetch<ReturnResponse[]>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/returns`,
        { token },
      ),
    ])
      .then(([refundList, returnList]) => {
        if (!cancelled) {
          setRefunds(refundList);
          setReturns(returnList);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          if (err instanceof ApiError && err.status === 401) {
            setSessionExpired(true);
          }
          setError(
            err instanceof ApiError
              ? err.message
              : "Failed to load refunds and returns",
          );
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [ready, tenantSlug, token, revision]);

  const tenantQuery = tenantSlug
    ? `?tenant=${encodeURIComponent(tenantSlug)}`
    : "";

  return (
    <div className="min-h-screen bg-slate-50">
      <Header surfaceName="Storefront" tenantSlug={tenantSlug} />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-semibold text-slate-900">
              Returns &amp; Refunds
            </h1>
            <Link
              href={`/orders${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← View Orders
            </Link>
          </div>

          {sessionExpired ? (
            <div
              role="alert"
              className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
            >
              Your session has expired.{" "}
              <Link href={`/${tenantQuery}`} className="font-semibold underline">
                Sign in again
              </Link>{" "}
              to view your refunds.
            </div>
          ) : null}

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            <h2 className="text-sm font-semibold text-slate-900">
              Refund Requests ({refunds.length})
            </h2>
            {!tenantSlug || !token ? (
              <p className="mt-3 text-sm text-slate-500">
                Select a tenant store and sign in on the Catalog page to view
                your refund requests.
              </p>
            ) : loading ? (
              <p className="mt-3 text-sm text-slate-500">
                Loading refund requests...
              </p>
            ) : error ? (
              <p className="mt-3 text-sm text-red-600">{error}</p>
            ) : refunds.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">
                No refund requests submitted yet.
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Request</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2 pr-4">Amount</th>
                      <th className="py-2 pr-4">Created</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {refunds.map((req) => {
                      const displayAmount =
                        req.approved_amount_minor ??
                        req.latest_decision?.calculated_amount_minor ??
                        req.requested_amount_minor;
                      return (
                        <tr key={req.id}>
                          <td className="py-3 pr-4">
                            <p className="font-mono text-xs font-medium text-slate-900">
                              {req.id.slice(0, 8)}…
                            </p>
                            <p className="mt-0.5 line-clamp-1 text-xs text-slate-500">
                              {req.reason}
                            </p>
                          </td>
                          <td className="py-3 pr-4">
                            <RefundStatusBadge status={req.status} />
                          </td>
                          <td className="py-3 pr-4 font-mono text-xs text-slate-800">
                            {displayAmount != null
                              ? formatMoney(displayAmount, req.currency)
                              : "Full order"}
                          </td>
                          <td className="py-3 pr-4 text-xs text-slate-500">
                            {new Date(req.created_at).toLocaleString()}
                          </td>
                          <td className="py-3 text-right">
                            <Link
                              href={`/refunds/${req.id}${tenantQuery}`}
                              className="text-xs font-medium text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
                            >
                              View Details
                            </Link>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {returns.length > 0 ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="text-sm font-semibold text-slate-900">
                Return Requests ({returns.length})
              </h2>
              <div className="mt-3 divide-y divide-slate-100">
                {returns.map((ret) => (
                  <div
                    key={ret.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3 text-xs"
                  >
                    <div>
                      <p className="font-mono font-medium text-slate-900">
                        Return {ret.id.slice(0, 8)}… · Order{" "}
                        {ret.order_id.slice(0, 8)}…
                      </p>
                      <p className="mt-0.5 text-slate-600">{ret.reason}</p>
                    </div>
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 font-medium text-slate-700">
                      {ret.status}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          ) : null}
        </Container>
      </main>
    </div>
  );
}
