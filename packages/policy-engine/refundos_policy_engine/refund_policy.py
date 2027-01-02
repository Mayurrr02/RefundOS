"""Deterministic refund eligibility, calculation, risk, and threshold policy engine.

Zero LLM dependencies: every decision is reproducible from the input facts and
versioned tenant policy snapshot.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RefundPolicyOutcome(StrEnum):
    """Deterministic routing outcome for a refund request."""

    AUTO_APPROVED = "auto_approved"
    AWAITING_HUMAN_APPROVAL = "awaiting_human_approval"
    NEEDS_INFORMATION = "needs_information"
    REJECTED = "rejected"
    RISK_REVIEW = "risk_review"


class PolicyOrderItemInput(BaseModel):
    """Order line-item facts for deterministic refund calculation."""

    model_config = ConfigDict(frozen=True)

    order_item_id: UUID
    product_id: UUID
    unit_price_minor: int = Field(ge=0)
    quantity_purchased: int = Field(gt=0)
    quantity_previously_returned: int = Field(default=0, ge=0)
    line_total_minor: int = Field(ge=0)


class PolicyReturnItemInput(BaseModel):
    """Requested return item and quantity."""

    model_config = ConfigDict(frozen=True)

    order_item_id: UUID
    quantity: int = Field(gt=0)


class PolicySnapshotInput(BaseModel):
    """Versioned tenant refund policy snapshot."""

    model_config = ConfigDict(frozen=True)

    policy_id: UUID
    version: int = Field(ge=1)
    auto_refund_threshold_minor: int = Field(default=500_000, ge=0)
    return_window_days: int = Field(default=30, ge=0)
    require_photo: bool = False
    require_video: bool = False
    require_evidence_above_minor: int | None = Field(default=None, ge=0)
    refund_tax_proportionally: bool = True
    refund_shipping: bool = False
    allow_partial_refunds: bool = True
    max_prior_refund_ratio_pct: int = Field(default=80, ge=1, le=100)
    restricted_product_ids: tuple[UUID, ...] = ()


class RefundEvaluationInput(BaseModel):
    """Complete deterministic input facts for refund policy evaluation."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    refund_request_id: UUID
    request_tenant_id: UUID
    order_tenant_id: UUID
    customer_id: UUID
    order_customer_id: UUID
    order_status: str
    order_currency: str
    requested_currency: str
    order_created_at: datetime
    evaluated_at: datetime
    order_subtotal_minor: int = Field(ge=0)
    order_tax_minor: int = Field(ge=0)
    order_shipping_minor: int = Field(ge=0)
    order_total_minor: int = Field(ge=0)
    payment_captured: bool
    payment_currency: str
    payment_captured_amount_minor: int = Field(ge=0)
    prior_refunded_amount_minor: int = Field(default=0, ge=0)
    pending_refund_amount_minor: int = Field(default=0, ge=0)
    has_duplicate_active_request: bool = False
    prior_refund_count_for_customer: int = Field(default=0, ge=0)
    total_order_count_for_customer: int = Field(default=0, ge=0)
    order_items: tuple[PolicyOrderItemInput, ...] = ()
    return_items: tuple[PolicyReturnItemInput, ...] = ()
    requested_amount_minor: int | None = Field(default=None, ge=1)
    uploaded_types: tuple[str, ...] = ()
    evidence_provided: bool = False
    evidence_consistent: bool = True
    policy: PolicySnapshotInput


class RefundEvaluationResult(BaseModel):
    """Audit-ready deterministic policy evaluation output."""

    model_config = ConfigDict(frozen=True)

    outcome: RefundPolicyOutcome
    eligible: bool
    approved_amount_minor: int = Field(ge=0)
    remaining_refundable_minor: int = Field(ge=0)
    requires_human_approval: bool
    risk_score: int = Field(ge=0, le=100)
    risk_signals: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    rule_ids: tuple[str, ...] = ()
    policy_id: UUID
    policy_version: int


def _rejected(
    inp: RefundEvaluationInput,
    *,
    remaining_minor: int,
    reason: str,
    rule_id: str,
    risk_signals: tuple[str, ...] = (),
    risk_score: int = 0,
) -> RefundEvaluationResult:
    return RefundEvaluationResult(
        outcome=RefundPolicyOutcome.REJECTED,
        eligible=False,
        approved_amount_minor=0,
        remaining_refundable_minor=remaining_minor,
        requires_human_approval=False,
        risk_score=risk_score,
        risk_signals=risk_signals,
        reasons=(reason,),
        rule_ids=(rule_id,),
        policy_id=inp.policy.policy_id,
        policy_version=inp.policy.version,
    )


def evaluate_refund_policy(inp: RefundEvaluationInput) -> RefundEvaluationResult:
    """Deterministically evaluate refund eligibility, amount, risk, and approval routing."""
    remaining_minor = max(
        0,
        inp.payment_captured_amount_minor
        - inp.prior_refunded_amount_minor
        - inp.pending_refund_amount_minor,
    )

    if inp.request_tenant_id != inp.tenant_id or inp.order_tenant_id != inp.tenant_id:
        return _rejected(
            inp,
            remaining_minor=0,
            reason="Order or request does not belong to the active tenant",
            rule_id="tenant_ownership_check",
        )

    if inp.customer_id != inp.order_customer_id:
        return _rejected(
            inp,
            remaining_minor=0,
            reason="Customer does not own the order",
            rule_id="customer_ownership_check",
        )

    req_ccy = inp.requested_currency.strip().upper()
    ord_ccy = inp.order_currency.strip().upper()
    pay_ccy = inp.payment_currency.strip().upper()
    if not (req_ccy == ord_ccy == pay_ccy):
        return _rejected(
            inp,
            remaining_minor=0,
            reason="Currency mismatch across order, payment, and refund request",
            rule_id="currency_match_check",
        )

    if inp.has_duplicate_active_request:
        return _rejected(
            inp,
            remaining_minor=remaining_minor,
            reason="An active refund request already exists for this order",
            rule_id="duplicate_active_request_check",
        )

    if inp.order_status not in ("paid", "fulfilled"):
        return _rejected(
            inp,
            remaining_minor=remaining_minor,
            reason=(
                "This order isn't eligible because it hasn't been paid."
                if inp.order_status in ("pending_payment", "payment_failed")
                else "This order's status does not allow a refund."
            ),
            rule_id="order_state_check",
        )

    if not inp.payment_captured or inp.payment_captured_amount_minor <= 0:
        return _rejected(
            inp,
            remaining_minor=0,
            reason="Payment has not been captured",
            rule_id="payment_captured_check",
        )

    elapsed_days = (inp.evaluated_at - inp.order_created_at).days
    if elapsed_days > inp.policy.return_window_days:
        return _rejected(
            inp,
            remaining_minor=remaining_minor,
            reason=f"Return window of {inp.policy.return_window_days} days has expired",
            rule_id="return_window_check",
        )

    if remaining_minor <= 0:
        return _rejected(
            inp,
            remaining_minor=0,
            reason="No remaining refundable balance on this payment",
            rule_id="remaining_balance_check",
        )

    # Calculate deterministic refund amount in integer minor units
    restricted = set(inp.policy.restricted_product_ids)
    if not inp.return_items and any(item.product_id in restricted for item in inp.order_items):
        return _rejected(
            inp,
            remaining_minor=remaining_minor,
            reason="Select eligible return items for an order containing restricted products",
            rule_id="restricted_product_check",
        )

    if inp.return_items:
        items_by_id = {item.order_item_id: item for item in inp.order_items}
        item_subtotal_minor = 0
        total_remaining_qty_in_order = 0
        total_requested_qty = 0

        for oi in inp.order_items:
            total_remaining_qty_in_order += max(
                0, oi.quantity_purchased - oi.quantity_previously_returned
            )

        seen_items: set[UUID] = set()
        for ret_item in inp.return_items:
            if ret_item.order_item_id in seen_items:
                return _rejected(
                    inp,
                    remaining_minor=remaining_minor,
                    reason="Duplicate order_item_id in return items",
                    rule_id="return_item_uniqueness_check",
                )
            seen_items.add(ret_item.order_item_id)

            order_item = items_by_id.get(ret_item.order_item_id)
            if order_item is None:
                return _rejected(
                    inp,
                    remaining_minor=remaining_minor,
                    reason="Return item does not belong to this order",
                    rule_id="return_item_ownership_check",
                )
            if order_item.product_id in restricted:
                return _rejected(
                    inp,
                    remaining_minor=remaining_minor,
                    reason="Product is restricted from refunds by tenant policy",
                    rule_id="restricted_product_check",
                )
            available_qty = order_item.quantity_purchased - order_item.quantity_previously_returned
            if ret_item.quantity > available_qty:
                return _rejected(
                    inp,
                    remaining_minor=remaining_minor,
                    reason="Return quantity exceeds remaining returnable quantity",
                    rule_id="return_quantity_check",
                )
            item_subtotal_minor += order_item.unit_price_minor * ret_item.quantity
            total_requested_qty += ret_item.quantity

        tax_share_minor = 0
        if inp.policy.refund_tax_proportionally and inp.order_subtotal_minor > 0:
            tax_share_minor = (
                inp.order_tax_minor * item_subtotal_minor
            ) // inp.order_subtotal_minor

        shipping_share_minor = 0
        if (
            inp.policy.refund_shipping
            and inp.prior_refunded_amount_minor == 0
            and total_requested_qty == total_remaining_qty_in_order
        ):
            shipping_share_minor = inp.order_shipping_minor

        calculated_minor = min(
            item_subtotal_minor + tax_share_minor + shipping_share_minor,
            remaining_minor,
        )
    else:
        calculated_minor = (
            inp.requested_amount_minor
            if inp.requested_amount_minor is not None
            else remaining_minor
        )
        if calculated_minor > remaining_minor:
            return _rejected(
                inp,
                remaining_minor=remaining_minor,
                reason="Requested refund amount exceeds remaining refundable balance",
                rule_id="requested_amount_balance_check",
            )

    if inp.requested_amount_minor is not None and inp.requested_amount_minor < calculated_minor:
        calculated_minor = inp.requested_amount_minor

    if calculated_minor <= 0:
        return _rejected(
            inp,
            remaining_minor=remaining_minor,
            reason="Calculated refund amount must be positive",
            rule_id="positive_refund_amount_check",
        )

    if not inp.policy.allow_partial_refunds and calculated_minor < remaining_minor:
        return _rejected(
            inp,
            remaining_minor=remaining_minor,
            reason="Partial refunds are disabled by tenant policy",
            rule_id="partial_refund_policy_check",
        )

    missing = []
    if inp.policy.require_photo and not any(t.startswith("image/") for t in inp.uploaded_types):
        missing.append("Upload a product photo (JPEG, PNG or WebP).")
    if inp.policy.require_video and "video/mp4" not in inp.uploaded_types:
        missing.append("Upload a continuous unboxing video (MP4).")
    if missing or (
        inp.policy.require_evidence_above_minor is not None
        and calculated_minor > inp.policy.require_evidence_above_minor
        and not inp.evidence_provided
    ):
        return RefundEvaluationResult(
            outcome=RefundPolicyOutcome.NEEDS_INFORMATION,
            eligible=True,
            approved_amount_minor=calculated_minor,
            remaining_refundable_minor=remaining_minor,
            requires_human_approval=False,
            risk_score=0,
            risk_signals=(),
            reasons=tuple(missing) or ("Supporting evidence is required for this refund amount",),
            rule_ids=("evidence_completeness_check",),
            policy_id=inp.policy.policy_id,
            policy_version=inp.policy.version,
        )

    # Deterministic risk signals
    risk_score = 0
    risk_signals: list[str] = []
    if inp.evidence_provided and not inp.evidence_consistent:
        risk_score += 60
        risk_signals.append("inconsistent_evidence")
    if inp.prior_refund_count_for_customer >= 3:
        risk_score += 40
        risk_signals.append("frequent_refund_requester")
    if (
        inp.total_order_count_for_customer > 0
        and inp.prior_refund_count_for_customer >= 2
        and (inp.prior_refund_count_for_customer * 100) // inp.total_order_count_for_customer
        >= inp.policy.max_prior_refund_ratio_pct
    ):
        risk_score += 35
        risk_signals.append("high_prior_refund_ratio")
    if inp.pending_refund_amount_minor > 0:
        risk_score += 30
        risk_signals.append("concurrent_pending_refund")

    risk_score = min(100, risk_score)
    if risk_score >= 50:
        return RefundEvaluationResult(
            outcome=RefundPolicyOutcome.RISK_REVIEW,
            eligible=True,
            approved_amount_minor=calculated_minor,
            remaining_refundable_minor=remaining_minor,
            requires_human_approval=True,
            risk_score=risk_score,
            risk_signals=tuple(risk_signals),
            reasons=("High-risk refund signals require human review",),
            rule_ids=("deterministic_risk_check",),
            policy_id=inp.policy.policy_id,
            policy_version=inp.policy.version,
        )

    review_media = inp.policy.require_photo or inp.policy.require_video
    if not review_media and calculated_minor <= inp.policy.auto_refund_threshold_minor:
        return RefundEvaluationResult(
            outcome=RefundPolicyOutcome.AUTO_APPROVED,
            eligible=True,
            approved_amount_minor=calculated_minor,
            remaining_refundable_minor=remaining_minor,
            requires_human_approval=False,
            risk_score=risk_score,
            risk_signals=tuple(risk_signals),
            reasons=("Eligible refund is within tenant auto-refund threshold",),
            rule_ids=("eligibility_passed", "auto_refund_threshold_check"),
            policy_id=inp.policy.policy_id,
            policy_version=inp.policy.version,
        )

    return RefundEvaluationResult(
        outcome=RefundPolicyOutcome.AWAITING_HUMAN_APPROVAL,
        eligible=True,
        approved_amount_minor=calculated_minor,
        remaining_refundable_minor=remaining_minor,
        requires_human_approval=True,
        risk_score=risk_score,
        risk_signals=tuple(risk_signals),
        reasons=("A reviewer must verify the uploaded evidence.",)
        if review_media
        else ("Eligible refund exceeds tenant auto-refund threshold",),
        rule_ids=(
            "eligibility_passed",
            "media_review" if review_media else "human_approval_threshold_check",
        ),
        policy_id=inp.policy.policy_id,
        policy_version=inp.policy.version,
    )
