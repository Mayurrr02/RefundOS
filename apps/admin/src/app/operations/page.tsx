"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError, getApiBaseUrl } from "@/lib/api";
import {
  formatMoney,
  type ObservabilityResponse,
  type OperationsAnalyticsResponse,
  type OperationsRefundListResponse,
  type ReconcileResultResponse,
} from "@/lib/types";
import { useAdminSession } from "@/lib/useAdminSession";

const PAGE_SIZE = 10;

export default function AdminOperationsPage() {
  const { token, currentTenant, ready } = useAdminSession();

  const [filters, setFilters] = useState(new URLSearchParams());
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);

  const [analytics, setAnalytics] =
    useState<OperationsAnalyticsResponse | null>(null);
  const [refunds, setRefunds] =
    useState<OperationsRefundListResponse | null>(null);
  const [observability, setObservability] =
    useState<ObservabilityResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reconciling, setReconciling] = useState(false);
  const [reconcileMessage, setReconcileMessage] = useState<string | null>(null);

  const dates = new URLSearchParams();
  for (const key of ["date_from", "date_to"]) {
    const value = filters.get(key);
    if (value) dates.set(key, value);
  }
  const dateQuery = dates.size ? `?${dates}` : "";

  useEffect(() => {
    if (!ready || !token || !currentTenant) return;
    const controller = new AbortController();
    const { signal } = controller;
    const params = new URLSearchParams(filters);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(offset));

    async function load() {
      if (signal.aborted) return;
      setLoading(true);
      setError(null);
      try {
        const options = { token, signal };
        const [summary, page, metrics] = await Promise.all([
          apiFetch<OperationsAnalyticsResponse>(
            `/api/v1/operations/analytics${dateQuery}`, options,
          ),
          apiFetch<OperationsRefundListResponse>(
            `/api/v1/operations/refunds?${params}`, options,
          ),
          apiFetch<ObservabilityResponse>("/api/v1/operations/observability", options),
        ]);
        if (signal.aborted) return;
        setAnalytics(summary);
        setRefunds(page);
        setObservability(metrics);
      } catch (err) {
        if (!signal.aborted) {
          setError(err instanceof ApiError ? err.message : "Failed to load operations dashboard");
        }
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }
    void Promise.resolve().then(load);
    return () => controller.abort();
  }, [ready, token, currentTenant, filters, dateQuery, offset, revision]);

  const handleFilterSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const params = new URLSearchParams();
    for (const [key, raw] of new FormData(e.currentTarget)) {
      const value = String(raw).trim();
      if (!value) continue;
      if (key === "date_from") params.set(key, value + "T00:00:00Z");
      else if (key === "date_to") params.set(key, value + "T23:59:59.999999Z");
      else params.set(key, value);
    }
    setOffset(0);
    setFilters(params);
  };

  const handleExportCsv = async () => {
    if (!token) return;
    const res = await fetch(
      `${getApiBaseUrl()}/api/v1/operations/analytics/export${dateQuery}`,
      {
        headers: { Authorization: `Bearer ${token}` },
      },
    );
    if (!res.ok) {
      setError(`CSV export failed (${res.status})`);
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "refundos-analytics.csv";
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleReconcile = async () => {
    if (!token || reconciling) return;
    setReconciling(true);
    setReconcileMessage(null);
    setError(null);
    try {
      const res = await apiFetch<ReconcileResultResponse>(
        "/api/v1/operations/reconcile",
        { method: "POST", token },
      );
      setReconcileMessage(
        `Reconciliation completed: ${res.reconciled_count} execution(s) processed.`,
      );
      setRevision((value) => value + 1);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Reconciliation run failed",
      );
    } finally {
      setReconciling(false);
    }
  };

  const currencyEntries = Object.values(analytics?.currency_metrics ?? {});

  return (
    <div className="min-h-screen bg-slate-50">
      <Header
        surfaceName="Admin"
        tenantSlug={currentTenant?.slug}
      />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="text-xl font-semibold text-slate-900">
                Analytics &amp; Refund Operations Center
              </h1>
              <p className="mt-1 text-xs text-slate-500">
                Tenant-scoped refund metrics (separated by currency),
                reconciliation controls, and operational alerts.
              </p>
            </div>
            <div className="flex items-center gap-2">
              {token && currentTenant ? (
                <>
                  <button
                    type="button"
                    onClick={() => void handleExportCsv()}
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Export CSV
                  </button>
                  <button
                    type="button"
                    disabled={reconciling}
                    onClick={() => void handleReconcile()}
                    className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                  >
                    {reconciling ? "Reconciling..." : "Reconcile Pending"}
                  </button>
                </>
              ) : null}
              <Link
                href="/"
                className="text-xs font-medium text-slate-600 hover:text-slate-900"
              >
                ← Overview
              </Link>
            </div>
          </div>

          {reconcileMessage ? (
            <div
              role="status"
              className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs font-medium text-emerald-800"
            >
              {reconcileMessage}
            </div>
          ) : null}

          {error ? (
            <div
              role="alert"
              className="rounded-md border border-red-200 bg-red-50 p-3 text-xs font-medium text-red-700"
            >
              {error}
            </div>
          ) : null}

          {!token || !currentTenant ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-xs">
              Sign in as an <code className="font-mono">owner</code> or{" "}
              <code className="font-mono">admin</code> and select an active
              tenant on the{" "}
              <Link href="/" className="underline">
                Overview
              </Link>{" "}
              page.
            </section>
          ) : loading && !analytics ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-xs">
              Loading operations dashboard...
            </section>
          ) : analytics ? (
            <>
              <section className="metrics grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
                  <p className="text-xs font-medium uppercase text-slate-500">
                    Total Requests
                  </p>
                  <p className="mt-1 font-mono text-2xl font-semibold text-slate-900">
                    {analytics.total_refund_requests}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
                  <p className="text-xs font-medium uppercase text-slate-500">
                    Pending Approvals
                  </p>
                  <p className="mt-1 font-mono text-2xl font-semibold text-amber-700">
                    {analytics.pending_approvals_count}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
                  <p className="text-xs font-medium uppercase text-slate-500">
                    Reconciliation Backlog
                  </p>
                  <p className="mt-1 font-mono text-2xl font-semibold text-slate-900">
                    {analytics.reconciliation_backlog_count}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
                  <p className="text-xs font-medium uppercase text-slate-500">
                    Risk Review
                  </p>
                  <p className="mt-1 font-mono text-2xl font-semibold text-slate-900">
                    {analytics.risk_review_count}
                  </p>
                </div>
              </section>

              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
                <h2 className="text-sm font-semibold text-slate-900">
                  Financial Metrics by Currency
                </h2>
                {currencyEntries.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500">
                    No currency volume recorded in selected range.
                  </p>
                ) : (
                  <div className="mt-3 grid gap-4 sm:grid-cols-2">
                    {currencyEntries.map((cm) => (
                      <div
                        key={cm.currency}
                        className="rounded-md border border-slate-200 bg-slate-50 p-4 text-xs space-y-1.5"
                      >
                        <div className="flex items-center justify-between font-semibold text-slate-900">
                          <span>{cm.currency}</span>
                          <span>{cm.request_count} requests</span>
                        </div>
                        <p className="text-slate-600">
                          Requested:{" "}
                          <span className="font-mono font-medium text-slate-900">
                            {formatMoney(cm.total_requested_minor, cm.currency)}
                          </span>
                        </p>
                        <p className="text-slate-600">
                          Approved:{" "}
                          <span className="font-mono font-medium text-slate-900">
                            {formatMoney(cm.total_approved_minor, cm.currency)}
                          </span>
                        </p>
                        <p className="text-slate-600">
                          Succeeded:{" "}
                          <span className="font-mono font-medium text-emerald-700">
                            {formatMoney(cm.total_succeeded_minor, cm.currency)}
                          </span>
                        </p>
                        <p className="text-slate-600">
                          Pending:{" "}
                          <span className="font-mono font-medium text-amber-700">
                            {formatMoney(cm.total_pending_minor, cm.currency)}
                          </span>
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs space-y-4">
                <h2 className="text-sm font-semibold text-slate-900">
                  Refund Operations Center
                </h2>
                <form
                  onSubmit={handleFilterSubmit}
                  className="grid gap-3 sm:grid-cols-5"
                >
                  <input
                    type="text"
                    aria-label="Search refunds"
                    placeholder="Search reason or ID..."
                    name="search"
                    className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-900"
                  />
                  <select
                    aria-label="Filter by status"
                    name="status"
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                  >
                    <option value="">All statuses</option>
                    <option value="awaiting_human_approval">
                      awaiting_human_approval
                    </option>
                    <option value="submitted">submitted</option>
                    <option value="needs_information">needs_information</option>
                    <option value="risk_review">risk_review</option>
                    <option value="cancelled">cancelled</option>
                    <option value="reconciliation_required">reconciliation_required</option>
                    <option value="approved">approved</option>
                    <option value="processing">processing</option>
                    <option value="succeeded">succeeded</option>
                    <option value="failed">failed</option>
                    <option value="rejected">rejected</option>
                  </select>
                  <select
                    aria-label="Filter by reconciliation status"
                    name="reconciliation_status"
                    className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
                  >
                    <option value="">All reconciliation</option>
                    <option value="pending">
                      pending
                    </option>
                    <option value="not_needed">not_needed</option>
                    <option value="discrepancy">discrepancy</option>
                    <option value="reconciled">reconciled</option>
                  </select>
                  <input
                    type="date"
                    aria-label="Date from"
                    name="date_from"
                    className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-900"
                  />
                  <div className="flex gap-2">
                    <input
                      type="date"
                      aria-label="Date to"
                      name="date_to"
                      className="w-full rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-900"
                    />
                    <button
                      type="submit"
                      className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
                    >
                      Apply
                    </button>
                  </div>
                </form>

                {refunds && refunds.items.length > 0 ? (
                  <>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="border-b border-slate-200 uppercase text-slate-500">
                          <tr>
                            <th className="py-2 pr-4">Refund</th>
                            <th className="py-2 pr-4">Status</th>
                            <th className="py-2 pr-4">Amount</th>
                            <th className="py-2 pr-4">Executions &amp; Errors</th>
                            <th className="py-2">Updated</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {refunds.items.map((item) => {
                            const amt =
                              item.approved_amount_minor ??
                              item.requested_amount_minor;
                            return (
                              <tr key={item.id}>
                                <td className="py-3 pr-4">
                                  <p className="font-mono font-medium text-slate-900">
                                    {item.id.slice(0, 8)}…
                                  </p>
                                  <p className="text-slate-500">{item.reason}</p>
                                </td>
                                <td className="py-3 pr-4">
                                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 font-medium text-slate-700">
                                    {item.status}
                                  </span>
                                </td>
                                <td className="py-3 pr-4 font-mono text-slate-800">
                                  {amt != null
                                    ? formatMoney(amt, item.currency)
                                    : "Full"}
                                </td>
                                <td className="py-3 pr-4 text-slate-600">
                                  {item.executions.length === 0 ? (
                                    <span>—</span>
                                  ) : (
                                    item.executions.map((ex) => (
                                      <div key={ex.id}>
                                        <span>
                                          {ex.status} ({ex.reconciliation_status})
                                        </span>
                                        {ex.last_error_code ? (
                                          <span className="ml-1 text-red-600">
                                            [{ex.last_error_code}]
                                          </span>
                                        ) : null}
                                        {ex.last_error_code && ex.last_error_detail ? (
                                          <p className="mt-1 max-w-sm break-words text-red-700">
                                            {ex.last_error_detail}
                                          </p>
                                        ) : null}
                                      </div>
                                    ))
                                  )}
                                </td>
                                <td className="py-3 text-slate-500">
                                  {new Date(item.updated_at).toLocaleString(undefined,{timeZone: currentTenant?.store?.time_zone, timeZoneName:"short"})}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                    <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-600">
                      <span>
                        Showing {offset + 1}–
                        {Math.min(offset + PAGE_SIZE, refunds.total)} of{" "}
                        {refunds.total}
                      </span>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={offset === 0}
                          onClick={() =>
                            setOffset((o) => Math.max(0, o - PAGE_SIZE))
                          }
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 disabled:opacity-50"
                        >
                          Previous
                        </button>
                        <button
                          type="button"
                          disabled={offset + PAGE_SIZE >= refunds.total}
                          onClick={() => setOffset((o) => o + PAGE_SIZE)}
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 disabled:opacity-50"
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-slate-500">
                    No matching refund requests found.
                  </p>
                )}
              </section>

              {observability ? (
                <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs space-y-4">
                  <h2 className="text-sm font-semibold text-slate-900">
                    Observability &amp; Operational Alerts
                  </h2>
                  {observability.alerts.length === 0 ? (
                    <p className="text-xs text-emerald-700">
                      All operational thresholds healthy — no active alerts.
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {observability.alerts.map((alert) => (
                        <div
                          key={alert.code}
                          className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
                        >
                          <strong className="uppercase">
                            [{alert.severity}] {alert.code}:
                          </strong>{" "}
                          {alert.message} (value: {alert.current_value})
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              ) : null}
            </>
          ) : null}
        </Container>
      </main>
    </div>
  );
}
