"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { apiFetch, ApiError, getApiBaseUrl } from "@/lib/api";
import { formatMoney, type ApprovalCaseDetailResponse } from "@/lib/types";
import { useSupportSession } from "@/lib/useSupportSession";

export default function ApprovalCaseDetailPage() {
  const params = useParams<{ requestId: string }>();
  const requestId = params.requestId;
  const { token, currentTenant, ready } = useSupportSession();

  const [detail, setDetail] = useState<ApprovalCaseDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [staleConflict, setStaleConflict] = useState(false);

  const [note, setNote] = useState("");
  const [showApproveConfirm, setShowApproveConfirm] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  async function download(id: string) {
    if (!token || !/^[a-f0-9-]{36}$/.test(id)) return;
    try {
      const res = await fetch(getApiBaseUrl() + "/api/v1/approval-tickets/" + encodeURIComponent(requestId) + "/evidence/" + id, {headers:{Authorization:"Bearer "+token}});
      if (!res.ok) throw new Error();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await res.blob());
      link.download = "evidence-"+id;
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
    } catch {setActionError("Could not download this attachment.");}
  }

  const loadDetail = useCallback(async () => {
    if (!token || !currentTenant) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    setStaleConflict(false);
    try {
      const data = await apiFetch<ApprovalCaseDetailResponse>(
        `/api/v1/approval-tickets/${encodeURIComponent(requestId)}`,
        { token },
      );
      setDetail(data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSessionExpired(true);
      }
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to load approval case",
      );
    } finally {
      setLoading(false);
    }
  }, [token, currentTenant, requestId]);

  useEffect(() => {
    if (!ready) return;
    void Promise.resolve().then(() => loadDetail());
  }, [ready, loadDetail]);

  const handleApprove = async () => {
    if (!token || submitting) return;
    setSubmitting(true);
    setActionError(null);
    setActionMessage(null);
    try {
      await apiFetch(
        `/api/v1/approval-tickets/${encodeURIComponent(requestId)}/approve`,
        {
          method: "POST",
          token,
          body: JSON.stringify({ note: note.trim() || null }),
        },
      );
      setShowApproveConfirm(false);
      setActionMessage(
        "Refund request approved. Authorization issued for separate backend execution.",
      );
      await loadDetail();
    } catch (err) {
      setShowApproveConfirm(false);
      if (err instanceof ApiError && err.status === 401) setSessionExpired(true);
      if (err instanceof ApiError && err.status === 409) setStaleConflict(true);
      setActionError(
        err instanceof ApiError ? err.message : "Failed to approve request",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const completeDemoRefund = async () => {
    if (!token || submitting || detail?.payment?.provider !== "demo") return;
    setSubmitting(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const result = await apiFetch<{ status: string }>(
        `/api/v1/refund-requests/${encodeURIComponent(requestId)}/execute`,
        { method: "POST", token },
      );
      setActionMessage(result.status === "succeeded"
        ? "Demo refund completed. No money was transferred."
        : `Demo refund status: ${result.status.replaceAll("_", " ")}`);
      await loadDetail();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to complete the demo refund.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleReject = async () => {
    if (!token || submitting) return;
    const trimmed = note.trim();
    if (trimmed.length < 3) {
      setActionError(
        "A rejection reason of at least 3 non-whitespace characters is mandatory.",
      );
      return;
    }
    setSubmitting(true);
    setActionError(null);
    setActionMessage(null);
    try {
      await apiFetch(
        `/api/v1/approval-tickets/${encodeURIComponent(requestId)}/reject`,
        {
          method: "POST",
          token,
          body: JSON.stringify({ note: trimmed }),
        },
      );
      setActionMessage("Refund request rejected.");
      await loadDetail();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setSessionExpired(true);
      if (err instanceof ApiError && err.status === 409) setStaleConflict(true);
      setActionError(
        err instanceof ApiError ? err.message : "Failed to reject request",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const req = detail?.refund_request;
  const isDecidable = req?.status === "awaiting_human_approval";

  return (
    <div className="min-h-screen bg-slate-50">
      <Header
        surfaceName="Support"
        tenantSlug={currentTenant?.slug}
      />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-semibold text-slate-900">
              Approval Case Review
            </h1>
            <Link
              href="/approvals"
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← Approval Queue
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
              to continue.
            </div>
          ) : null}

          {staleConflict ? (
            <div
              role="alert"
              className="flex items-center justify-between rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
            >
              <span>
                This case was modified by another reviewer or process. Refresh
                to load the latest state.
              </span>
              <button
                type="button"
                onClick={() => void loadDetail()}
                className="rounded border border-amber-300 bg-white px-2.5 py-1 font-medium text-amber-900"
              >
                Refresh
              </button>
            </div>
          ) : null}

          <div aria-live="polite">
            {actionMessage ? (
              <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs font-medium text-emerald-800">
                {actionMessage}
              </div>
            ) : null}
            {actionError ? (
              <div className="rounded-md border border-red-200 bg-red-50 p-3 text-xs font-medium text-red-700">
                {actionError}
              </div>
            ) : null}
          </div>

          {!token || !currentTenant ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-xs">
              Sign in and select an active tenant on the{" "}
              <Link href="/" className="underline">
                Overview
              </Link>{" "}
              page to review this case.
            </section>
          ) : loading ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-xs">
              Loading case details...
            </section>
          ) : error || !detail || !req ? (
            <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-red-600 shadow-xs">
              {error ?? "Case not found"}
            </section>
          ) : (
            <>
              <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs space-y-6">
                <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                  <div>
                    <p className="font-mono text-sm font-semibold text-slate-900">
                      Refund {req.id.slice(0, 8)}…
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Submitted {new Date(req.created_at).toLocaleString()} ·
                      Policy v{req.policy_version}
                    </p>
                  </div>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
                    {req.status.replaceAll("_", " ")}
                  </span>
                </div>

                <div className="case-summary grid gap-6 md:grid-cols-2">
                  <div className="space-y-2 text-xs">
                    <h2 className="text-sm font-semibold text-slate-900">
                      Customer &amp; Prior Refund History
                    </h2>
                    <p className="text-slate-700">
                      <span className="font-medium">{detail.customer.name}</span>{" "}
                      ({detail.customer.email})
                    </p>
                    <p className="text-slate-600">
                      Prior refunds on order:{" "}
                      <span className="font-mono font-semibold text-slate-900">
                        {detail.prior_refund_count}
                      </span>{" "}
                      (
                      <span className="font-mono font-semibold text-slate-900">
                        {formatMoney(
                          detail.prior_refunded_amount_minor,
                          detail.order.currency,
                        )}
                      </span>
                      )
                    </p>
                    <p className="text-slate-600">
                      Customer reason: <span className="text-slate-800">{req.reason}</span>
                    </p>
                  </div>

                  <div className="space-y-2 text-xs">
                    <h2 className="text-sm font-semibold text-slate-900">
                      Order &amp; Payment Context
                    </h2>
                    <p className="text-slate-700">
                      Order{" "}
                      <span className="font-mono font-semibold">
                        {detail.order.order_number}
                      </span>{" "}
                      ({detail.order.status}) · Total{" "}
                      <span className="font-mono font-semibold">
                        {formatMoney(
                          detail.order.total_minor,
                          detail.order.currency,
                        )}
                      </span>
                    </p>
                    {detail.payment ? (
                      <p className="text-slate-600">
                        Payment: {detail.payment.provider} ·{" "}
                        {detail.payment.status} ·{" "}
                        <span className="font-mono">
                          {detail.payment.provider_payment_id ?? "pending"}
                        </span>
                      </p>
                    ) : null}
                    <p className="text-slate-600">
                      Requested:{" "}
                      <span className="font-mono font-semibold text-slate-900">
                        {req.requested_amount_minor != null
                          ? formatMoney(req.requested_amount_minor, req.currency)
                          : "Full eligible"}
                      </span>{" "}
                      · Calculated:{" "}
                      <span className="font-mono font-semibold text-slate-900">
                        {req.latest_decision
                          ? formatMoney(
                              req.latest_decision.calculated_amount_minor,
                              req.currency,
                            )
                          : "—"}
                      </span>
                    </p>
                  </div>
                </div>

                {req.latest_decision ? (
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-4 text-xs space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">
                        Initial policy decision:{" "}
                        {req.latest_decision.outcome}
                      </span>
                      <span className="font-mono text-slate-600">
                        Risk Score: {req.latest_decision.risk_score}
                      </span>
                    </div>
                    {req.latest_decision.reasons.length > 0 ? (
                      <ul className="list-disc pl-4 text-slate-700">
                        {req.latest_decision.reasons.map((r) => (
                          <li key={r}>{r}</li>
                        ))}
                      </ul>
                    ) : null}
                    {req.latest_decision.risk_signals.length > 0 ? (
                      <p className="text-amber-800">
                        Risk signals:{" "}
                        {req.latest_decision.risk_signals.join(", ")}
                      </p>
                    ) : null}
                  </div>
                ) : null}

                {Object.keys(req.evidence).length > 0 ? (
                  <div className="text-xs">
                    <h2 className="text-sm font-semibold text-slate-900">
                      Submitted Evidence
                    </h2>
                    <pre className="mt-2 overflow-x-auto rounded-md border border-slate-200 bg-slate-50 p-3 font-mono text-slate-700">
                      {JSON.stringify({...req.evidence, files: undefined}, null, 2)}
                    </pre>
                    {Array.isArray(req.evidence.files) && req.evidence.files.map((file,i)=>file && (
                      <div className="mt-2 break-all" key={i}>
                      {file.file_id ? <button type="button" className="text-blue-700 underline" onClick={()=>void download(file.file_id)}>Download {String(file.filename)} ({String(file.content_type)})</button> : "Metadata only · "+String(file.filename)}
                      </div>))}
                  </div>
                ) : null}

                {req.approval ? (
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-4 text-xs space-y-1">
                    <p className="font-semibold text-slate-900">
                      Reviewer decision · {req.approval.decision}
                    </p>
                    <p className="text-slate-600">
                      Reviewer User:{" "}
                      <span className="font-mono">
                        {req.approval.reviewer_user_id}
                      </span>{" "}
                      · Decided{" "}
                      {new Date(req.approval.decided_at).toLocaleString()}
                    </p>
                    {req.status === "approved" && detail.payment?.provider === "demo" && (
                      <button
                        type="button"
                        className="mt-3 bg-slate-900 px-4 py-2 text-sm text-white disabled:opacity-50"
                        disabled={submitting}
                        onClick={() => void completeDemoRefund()}
                      >
                        {submitting ? "Processing…" : "Complete demo refund"}
                      </button>
                    )}
                    {req.approval.note ? (
                      <p className="text-slate-700">Note: {req.approval.note}</p>
                    ) : null}
                  </div>
                ) : null}
              </section>

              {isDecidable ? (
                <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs space-y-4">
                  <h2 className="text-sm font-semibold text-slate-900">
                    Reviewer Decision
                  </h2>
                  <div>
                    <label
                      htmlFor="reviewer-note"
                      className="block text-xs font-medium text-slate-700"
                    >
                      Reviewer Note (optional for approval, mandatory min 3
                      chars for rejection)
                    </label>
                    <textarea
                      id="reviewer-note"
                      rows={3}
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      placeholder="Document your decision rationale"
                      className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => {
                        setActionError(null);
                        setShowApproveConfirm(true);
                      }}
                      className="rounded-md bg-emerald-700 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
                    >
                      Approve Refund
                    </button>
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleReject()}
                      className="rounded-md border border-red-300 bg-white px-4 py-2 text-xs font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
                    >
                      {submitting ? "Submitting..." : "Reject Refund"}
                    </button>
                  </div>
                </section>
              ) : null}
            </>
          )}
        </Container>
      </main>

      {showApproveConfirm ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="approve-dialog-title"
            className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-lg"
          >
            <h2
              id="approve-dialog-title"
              className="text-base font-semibold text-slate-900"
            >
              Confirm Refund Approval
            </h2>
            <p className="mt-2 text-sm text-slate-600">
              Approving this request records your decision and issues a
              single-use backend authorization. It does not execute the payment
              directly.
            </p>
            <div className="mt-5 flex justify-end gap-3">
              <button
                type="button"
                disabled={submitting}
                onClick={() => setShowApproveConfirm(false)}
                className="rounded-md border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => void handleApprove()}
                className="rounded-md bg-emerald-700 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
              >
                {submitting ? "Approving..." : "Confirm Approval"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
