"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Container } from "@/components/Container";
import { Header } from "@/components/Header";
import { RefundStatusBadge } from "@/components/RefundStatusBadge";
import { apiFetch, ApiError } from "@/lib/api";
import {
  formatMoney,
  validateEvidenceFile,
  type RefundRequestResponse,
  type RefundTimelineResponse,
} from "@/lib/types";
import { useStorefrontSession } from "@/lib/useStorefrontSession";

const CANCELLABLE_STATUSES = new Set([
  "submitted",
  "needs_information",
  "awaiting_human_approval",
  "risk_review",
]);

export default function RefundDetailPage() {
  const params = useParams<{ requestId: string }>();
  const requestId = params.requestId;
  const { token, tenantSlug, ready } = useStorefrontSession();

  const [refund, setRefund] = useState<RefundRequestResponse | null>(null);
  const [timeline, setTimeline] = useState<RefundTimelineResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [staleConflict, setStaleConflict] = useState(false);

  const [infoNote, setInfoNote] = useState("");
  const [submittingInfo, setSubmittingInfo] = useState(false);

  const [evidenceFile, setEvidenceFile] = useState<File | null>(null);
  const [evidenceNote, setEvidenceNote] = useState("");
  const [uploadingEvidence, setUploadingEvidence] = useState(false);

  const [showCancelDialog, setShowCancelDialog] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!tenantSlug || !token) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    setStaleConflict(false);
    try {
      const [reqData, timelineData] = await Promise.all([
        apiFetch<RefundRequestResponse>(
          `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/refund-requests/${encodeURIComponent(requestId)}`,
          { token },
        ),
        apiFetch<RefundTimelineResponse>(
          `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/refund-requests/${encodeURIComponent(requestId)}/timeline`,
          { token },
        ),
      ]);
      setRefund(reqData);
      setTimeline(timelineData);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSessionExpired(true);
      }
      setError(
        err instanceof ApiError ? err.message : "Failed to load refund details",
      );
    } finally {
      setLoading(false);
    }
  }, [tenantSlug, token, requestId]);

  useEffect(() => {
    if (!ready) return;
    void Promise.resolve().then(() => loadData());
  }, [ready, loadData]);

  const handleSubmitInfo = async (e: FormEvent) => {
    e.preventDefault();
    if (!tenantSlug || !token || submittingInfo) return;
    const trimmed = infoNote.trim();
    if (!trimmed) {
      setActionError("Please enter additional details before submitting.");
      return;
    }
    setSubmittingInfo(true);
    setActionError(null);
    setActionMessage(null);
    try {
      await apiFetch<RefundRequestResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/refund-requests/${encodeURIComponent(requestId)}/information`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            note: trimmed,
            evidence: { customer_note: trimmed },
          }),
        },
      );
      setInfoNote("");
      setActionMessage("Additional information submitted.");
      await loadData();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setSessionExpired(true);
      if (err instanceof ApiError && err.status === 409) setStaleConflict(true);
      setActionError(
        err instanceof ApiError ? err.message : "Failed to submit information",
      );
    } finally {
      setSubmittingInfo(false);
    }
  };

  const handleUploadEvidence = async (e: FormEvent) => {
    e.preventDefault();
    if (!tenantSlug || !token || uploadingEvidence) return;
    if (!evidenceFile) {
      setActionError("Please choose an evidence file to upload.");
      return;
    }
    const validationErr = validateEvidenceFile(evidenceFile);
    if (validationErr) {
      setActionError(validationErr);
      return;
    }

    setUploadingEvidence(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const formData = new FormData();
      formData.append("file", evidenceFile);
      if (evidenceNote.trim()) {
        formData.append("note", evidenceNote.trim());
      }
      await apiFetch<RefundRequestResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/refund-requests/${encodeURIComponent(requestId)}/evidence`,
        {
          method: "POST",
          token,
          body: formData,
        },
      );
      setEvidenceFile(null);
      setEvidenceNote("");
      setActionMessage("Evidence uploaded successfully.");
      await loadData();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setSessionExpired(true);
      if (err instanceof ApiError && err.status === 409) setStaleConflict(true);
      setActionError(
        err instanceof ApiError ? err.message : "Failed to upload evidence",
      );
    } finally {
      setUploadingEvidence(false);
    }
  };

  const handleConfirmCancel = async () => {
    if (!tenantSlug || !token || cancelling) return;
    setCancelling(true);
    setActionError(null);
    setActionMessage(null);
    try {
      await apiFetch<RefundRequestResponse>(
        `/api/v1/storefront/${encodeURIComponent(tenantSlug)}/refund-requests/${encodeURIComponent(requestId)}/cancel`,
        {
          method: "POST",
          token,
        },
      );
      setShowCancelDialog(false);
      setActionMessage("Refund request cancelled.");
      await loadData();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setSessionExpired(true);
      if (err instanceof ApiError && err.status === 409) setStaleConflict(true);
      setShowCancelDialog(false);
      setActionError(
        err instanceof ApiError ? err.message : "Failed to cancel request",
      );
    } finally {
      setCancelling(false);
    }
  };

  const tenantQuery = tenantSlug
    ? `?tenant=${encodeURIComponent(tenantSlug)}`
    : "";

  return (
    <div className="min-h-screen bg-slate-50">
      <Header surfaceName="Storefront" port={3000} tenantSlug={tenantSlug} />
      <main className="py-8">
        <Container className="space-y-6">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-semibold text-slate-900">
              Refund Request Details
            </h1>
            <Link
              href={`/refunds${tenantQuery}`}
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              ← All Refunds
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
              to manage this refund request.
            </div>
          ) : null}

          {staleConflict ? (
            <div
              role="alert"
              className="flex items-center justify-between rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
            >
              <span>
                This refund request changed state on the server. Refresh to see
                the latest status.
              </span>
              <button
                type="button"
                onClick={() => void loadData()}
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

          <section className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs">
            {!tenantSlug || !token ? (
              <p className="text-sm text-slate-500">
                Please sign in on the Catalog page to view this refund request.
              </p>
            ) : loading ? (
              <p className="text-sm text-slate-500">Loading refund request...</p>
            ) : error || !refund ? (
              <p className="text-sm text-red-600">
                {error ?? "Refund request not found"}
              </p>
            ) : (
              <div className="space-y-6">
                <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                  <div>
                    <p className="font-mono text-sm font-semibold text-slate-900">
                      Refund {refund.id.slice(0, 8)}…
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Order{" "}
                      <Link
                        href={`/orders/${refund.order_id}${tenantQuery}`}
                        className="font-mono underline"
                      >
                        {refund.order_id.slice(0, 8)}…
                      </Link>{" "}
                      · Submitted {new Date(refund.created_at).toLocaleString()}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <RefundStatusBadge status={refund.status} />
                    {CANCELLABLE_STATUSES.has(refund.status) ? (
                      <button
                        type="button"
                        onClick={() => setShowCancelDialog(true)}
                        className="rounded-md border border-red-300 bg-white px-3 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
                      >
                        Cancel Request
                      </button>
                    ) : null}
                  </div>
                </div>

                <dl className="grid gap-4 text-sm sm:grid-cols-3">
                  <div>
                    <dt className="text-xs uppercase tracking-wider text-slate-500">
                      Requested Amount
                    </dt>
                    <dd className="mt-1 font-mono font-semibold text-slate-900">
                      {refund.requested_amount_minor != null
                        ? formatMoney(
                            refund.requested_amount_minor,
                            refund.currency,
                          )
                        : "Full eligible"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs uppercase tracking-wider text-slate-500">
                      Calculated / Approved
                    </dt>
                    <dd className="mt-1 font-mono font-semibold text-slate-900">
                      {refund.approved_amount_minor != null
                        ? formatMoney(
                            refund.approved_amount_minor,
                            refund.currency,
                          )
                        : refund.latest_decision
                          ? formatMoney(
                              refund.latest_decision.calculated_amount_minor,
                              refund.currency,
                            )
                          : "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs uppercase tracking-wider text-slate-500">
                      Reason
                    </dt>
                    <dd className="mt-1 text-slate-700">{refund.reason}</dd>
                  </div>
                </dl>

                {refund.latest_decision ? (
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-4 text-xs space-y-1.5">
                    <p className="font-semibold text-slate-800">
                      Policy Assessment ({refund.latest_decision.outcome})
                    </p>
                    {refund.latest_decision.reasons.length > 0 ? (
                      <ul className="list-disc pl-4 text-slate-600">
                        {refund.latest_decision.reasons.map((r) => (
                          <li key={r}>{r}</li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                ) : null}

                {refund.latest_execution ? (
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-4 text-xs space-y-1">
                    <p className="font-semibold text-slate-800">
                      Refund Execution ({refund.latest_execution.status})
                    </p>
                    <p className="text-slate-600">
                      Amount:{" "}
                      <span className="font-mono font-medium">
                        {formatMoney(
                          refund.latest_execution.amount_minor,
                          refund.latest_execution.currency,
                        )}
                      </span>{" "}
                      · Provider: {refund.latest_execution.provider}
                    </p>
                  </div>
                ) : null}

                {refund.status === "needs_information" ? (
                  <div className="grid gap-6 border-t border-slate-100 pt-5 md:grid-cols-2">
                    <form
                      onSubmit={(e) => void handleSubmitInfo(e)}
                      className="space-y-3 rounded-md border border-slate-200 p-4"
                    >
                      <h2 className="text-sm font-semibold text-slate-900">
                        Submit Missing Information
                      </h2>
                      <div>
                        <label
                          htmlFor="missing-info-note"
                          className="block text-xs font-medium text-slate-700"
                        >
                          Additional Details
                        </label>
                        <textarea
                          id="missing-info-note"
                          required
                          rows={3}
                          value={infoNote}
                          onChange={(e) => setInfoNote(e.target.value)}
                          placeholder="Provide the requested details"
                          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
                        />
                      </div>
                      <button
                        type="submit"
                        disabled={submittingInfo}
                        className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                      >
                        {submittingInfo ? "Submitting..." : "Submit Information"}
                      </button>
                    </form>

                    <form
                      onSubmit={(e) => void handleUploadEvidence(e)}
                      className="space-y-3 rounded-md border border-slate-200 p-4"
                    >
                      <h2 className="text-sm font-semibold text-slate-900">
                        Upload Evidence
                      </h2>
                      <div>
                        <label
                          htmlFor="evidence-file"
                          className="block text-xs font-medium text-slate-700"
                        >
                          File (JPEG, PNG, WebP, or PDF · max 5 MB)
                        </label>
                        <input
                          id="evidence-file"
                          type="file"
                          accept="image/jpeg,image/png,image/webp,application/pdf"
                          onChange={(e) =>
                            setEvidenceFile(e.target.files?.[0] ?? null)
                          }
                          className="mt-1 block w-full text-xs text-slate-700"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="evidence-note"
                          className="block text-xs font-medium text-slate-700"
                        >
                          Note (optional)
                        </label>
                        <input
                          id="evidence-note"
                          type="text"
                          value={evidenceNote}
                          onChange={(e) => setEvidenceNote(e.target.value)}
                          placeholder="Brief description of attachment"
                          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
                        />
                      </div>
                      <button
                        type="submit"
                        disabled={uploadingEvidence}
                        className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                      >
                        {uploadingEvidence ? "Uploading..." : "Upload Evidence"}
                      </button>
                    </form>
                  </div>
                ) : null}

                {timeline ? (
                  <div className="border-t border-slate-100 pt-5">
                    <h2 className="text-sm font-semibold text-slate-900">
                      Refund Timeline
                    </h2>
                    {timeline.events.length === 0 ? (
                      <p className="mt-2 text-xs text-slate-500">
                        No timeline events recorded yet.
                      </p>
                    ) : (
                      <ol className="mt-3 space-y-3">
                        {timeline.events.map((ev, idx) => (
                          <li
                            key={`${ev.timestamp}-${idx}`}
                            className="flex items-start justify-between gap-4 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs"
                          >
                            <div>
                              <p className="font-medium text-slate-900">
                                {ev.summary}
                              </p>
                              <p className="mt-0.5 font-mono text-slate-500">
                                {ev.event_type}
                              </p>
                            </div>
                            <time className="shrink-0 text-slate-500">
                              {new Date(ev.timestamp).toLocaleString()}
                            </time>
                          </li>
                        ))}
                      </ol>
                    )}
                  </div>
                ) : null}
              </div>
            )}
          </section>
        </Container>
      </main>

      {showCancelDialog ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="cancel-dialog-title"
            className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-lg"
          >
            <h2
              id="cancel-dialog-title"
              className="text-base font-semibold text-slate-900"
            >
              Cancel Refund Request?
            </h2>
            <p className="mt-2 text-sm text-slate-600">
              This will permanently cancel your refund request. You can submit a
              new request later if the order remains eligible.
            </p>
            <div className="mt-5 flex justify-end gap-3">
              <button
                type="button"
                disabled={cancelling}
                onClick={() => setShowCancelDialog(false)}
                className="rounded-md border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Keep Request
              </button>
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void handleConfirmCancel()}
                className="rounded-md bg-red-600 px-4 py-2 text-xs font-medium text-white hover:bg-red-700 disabled:opacity-50"
              >
                {cancelling ? "Cancelling..." : "Confirm Cancel"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
