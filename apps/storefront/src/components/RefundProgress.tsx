import { formatMoney, type RefundRequestResponse } from "@/lib/types";

const guidance: Record<string, string> = {
  submitted: "We received your request and will check it against the store policy.",
  needs_information: "Add the requested details or upload supporting evidence below.",
  awaiting_human_approval: "A reviewer needs to approve this request before payment can start.",
  risk_review: "A reviewer is checking the order and payment details.",
  approved: "Your refund is approved. Payment has not started yet.",
  processing: "The payment provider is processing your refund.",
  reconciliation_required: "The store needs to confirm the payment status with the provider.",
  failed: "The payment attempt failed. Contact the store with your refund reference.",
  succeeded: "The payment provider has confirmed your refund.",
  rejected: "This request did not meet the store’s refund policy.",
  cancelled: "This request was cancelled.",
};

export function RefundProgress({ refund }: { refund: RefundRequestResponse }) {
  const { status, latest_decision: decision, latest_execution: payment } = refund;
  const rejectedByReviewer = refund.approval?.decision === "rejected";
  const unpaid = decision?.rule_ids.includes("payment_captured_check") ||
    (decision?.rule_ids.includes("order_state_check") &&
      decision.reasons.some(reason => /pending_payment|payment_failed/.test(reason)));
  const rejection = rejectedByReviewer
    ? "The reviewer declined this request. Contact the store for details."
    : unpaid ? "This order isn't eligible because it hasn't been paid."
    : decision?.reasons[0] ? "Store policy: " + decision.reasons[0] : guidance.rejected;
  const amount = refund.approved_amount_minor ?? decision?.calculated_amount_minor ?? refund.requested_amount_minor;
  const approved = Boolean(payment) || ["approved", "processing", "succeeded"].includes(status);
  const steps = [
    ["Request", "Received", "done"],
    ["Decision", approved ? decision?.outcome === "auto_approved" ? "Auto-approved" : "Approved" :
      status === "rejected" ? "Declined" : status === "cancelled" ? "Cancelled" : "Pending review",
      approved ? "done" : "pending"],
    ["Payment", payment?.status.replaceAll("_", " ") ?? "Not started",
      status === "succeeded" ? "done" : status === "failed" ? "failed" : "pending"],
  ];
  return (
    <section className="refund-summary" aria-label="Refund progress">
      <p>{refund.approved_amount_minor != null ? "Approved amount" : "Estimated refund"}</p>
      <strong>{amount == null ? "Full eligible amount" : formatMoney(amount, refund.currency)}</strong>
      <p>{payment?.provider === "demo" && status === "succeeded"
        ? "Demo refund completed. No money was transferred."
        : status === "rejected" ? rejection : guidance[status] ?? "See the timeline for the latest update."}</p>
      <ol>
        {steps.map(([label, value, state], index) => (
          <li key={label} data-state={state}>
            <span aria-hidden="true">{state === "done" ? "✓" : state === "failed" ? "!" : index+1}</span>
            <div><small>{label}</small><b>{value}</b></div>
          </li>
        ))}
      </ol>
    </section>
  );
}
