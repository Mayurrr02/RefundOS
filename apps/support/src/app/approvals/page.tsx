"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError } from "@/lib/api";
import { formatMoney, type RefundRequestResponse } from "@/lib/types";
import { useSupportSession } from "@/lib/useSupportSession";

export default function ApprovalsQueuePage() {
  const { token, currentTenant, ready } = useSupportSession();
  const [tab, setTab] = useState<"pending" | "history">("pending");
  const [tickets, setTickets] = useState<RefundRequestResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);

  useEffect(() => {
    if (!ready) return;
    if (!token || !currentTenant) {
      Promise.resolve().then(() => setLoading(false));
      return;
    }

    let cancelled = false;
    Promise.resolve().then(() => {
      if (!cancelled) {
        setLoading(true);
        setError(null);
      }
    });

    const endpoint =
      tab === "pending"
        ? "/api/v1/approval-tickets"
        : "/api/v1/approval-tickets/history";

    apiFetch<RefundRequestResponse[]>(endpoint, { token })
      .then((data) => {
        if (!cancelled) {
          setTickets(data);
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
              : "Failed to load approval tickets",
          );
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [ready, token, currentTenant, tab]);

  return (
    <div className="min-h-screen bg-slate-50">
      <Header
        surfaceName="Support"
        port={3002}
        tenantSlug={currentTenant?.slug}
      />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="text-xl font-semibold text-slate-900">
                Refund Approval Queue
              </h1>
              <p className="mt-1 text-xs text-slate-500">
                Review escalated or above-threshold refund requests. Approvals
                authorize backend execution separately.
              </p>
            </div>
            <Link
              href="/"
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Reviewer Overview
            </Link>
          </div>

          {sessionExpired ? (
            <div
              role="alert"
              className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
            >
              Your session has expired.{" "}
              <Link href="/" className="font-semibold underline">
                Sign in again
              </Link>{" "}
              to review approval tickets.
            </div>
          ) : null}

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            <div className="flex gap-2 border-b border-slate-200 pb-4">
              <button
                type="button"
                onClick={() => setTab("pending")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                  tab === "pending"
                    ? "bg-slate-900 text-white"
                    : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                Pending Queue
              </button>
              <button
                type="button"
                onClick={() => setTab("history")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                  tab === "history"
                    ? "bg-slate-900 text-white"
                    : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                Approval History
              </button>
            </div>

            {!token || !currentTenant ? (
              <p className="mt-4 text-sm text-slate-500">
                Sign in and select an active tenant on the{" "}
                <Link href="/" className="underline">
                  Overview
                </Link>{" "}
                page to view approval tickets.
              </p>
            ) : loading ? (
              <p className="mt-4 text-sm text-slate-500">
                Loading approval tickets...
              </p>
            ) : error ? (
              <p className="mt-4 text-sm text-red-600">{error}</p>
            ) : tickets.length === 0 ? (
              <p className="mt-4 text-sm text-slate-500">
                {tab === "pending"
                  ? "No pending refund approvals in the queue."
                  : "No historical approval decisions yet."}
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Request</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2 pr-4">Calculated Amount</th>
                      <th className="py-2 pr-4">Created</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {tickets.map((ticket) => {
                      const amount =
                        ticket.approved_amount_minor ??
                        ticket.latest_decision?.calculated_amount_minor ??
                        ticket.requested_amount_minor;
                      return (
                        <tr key={ticket.id}>
                          <td className="py-3 pr-4">
                            <p className="font-mono text-xs font-medium text-slate-900">
                              {ticket.id.slice(0, 8)}…
                            </p>
                            <p className="mt-0.5 line-clamp-1 text-xs text-slate-500">
                              {ticket.reason}
                            </p>
                          </td>
                          <td className="py-3 pr-4">
                            <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                              {ticket.status.replaceAll("_", " ")}
                            </span>
                          </td>
                          <td className="py-3 pr-4 font-mono text-xs text-slate-800">
                            {amount != null
                              ? formatMoney(amount, ticket.currency)
                              : "—"}
                          </td>
                          <td className="py-3 pr-4 text-xs text-slate-500">
                            {new Date(ticket.created_at).toLocaleString()}
                          </td>
                          <td className="py-3 text-right">
                            <Link
                              href={`/approvals/${ticket.id}`}
                              className="text-xs font-medium text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
                            >
                              Review Case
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
        </Container>
      </main>
    </div>
  );
}
