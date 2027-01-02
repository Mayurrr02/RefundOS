"""Refund domain orchestration, durable authorization boundary, and reconciliation."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4, uuid5

from fastapi import status
from refundos_database import (
    AuditLog,
    Customer,
    NotificationEventType,
    Order,
    OrderItem,
    PaymentAttempt,
    PaymentAttemptStatus,
    ReconciliationStatus,
    RefundApproval,
    RefundApprovalDecision,
    RefundAuthorization,
    RefundAuthorizationStatus,
    RefundDecisionRecord,
    RefundExecution,
    RefundExecutionStatus,
    RefundPolicy,
    RefundRequest,
    RefundRequestStatus,
    ReturnRequest,
    ReturnRequestItem,
    ReturnRequestStatus,
    can_transition_refund_request,
)
from refundos_database.models.refund import EvidenceFile
from refundos_policy_engine import (
    PolicyOrderItemInput,
    PolicyReturnItemInput,
    PolicySnapshotInput,
    RefundEvaluationInput,
    RefundPolicyOutcome,
    evaluate_refund_policy,
)
from refundos_shared_schemas import (
    RefundApprovalResponse,
    RefundDecisionResponse,
    RefundEligibilityResponse,
    RefundExecutionResponse,
    RefundPolicyResponse,
    RefundRequestResponse,
    RefundTimelineEventResponse,
    RefundTimelineResponse,
    ReturnItemResponse,
    ReturnResponse,
)
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from refundos_api.errors import AppError
from refundos_api.metrics import metrics_registry
from refundos_api.payments import (
    PaymentOutcomeUnknown,
    PaymentProviderAdapter,
    PaymentProviderError,
    RefundOrderResult,
)
from refundos_api.services.notifications import enqueue_notification

AUTHORIZATION_TTL_MINUTES = 15
_LIST_BATCH_SIZE = 1000

_ACTIVE_REFUND_STATUSES = (
    RefundRequestStatus.SUBMITTED.value,
    RefundRequestStatus.NEEDS_INFORMATION.value,
    RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
    RefundRequestStatus.RISK_REVIEW.value,
    RefundRequestStatus.APPROVED.value,
    RefundRequestStatus.PROCESSING.value,
    RefundRequestStatus.RECONCILIATION_REQUIRED.value,
)


def serialize_refund_policy(policy: RefundPolicy) -> RefundPolicyResponse:
    """Serialize RefundPolicy ORM instance."""
    return RefundPolicyResponse(
        id=policy.id,
        tenant_id=policy.tenant_id,
        version=policy.version,
        is_active=policy.is_active,
        auto_refund_threshold_minor=policy.auto_refund_threshold_minor,
        return_window_days=policy.return_window_days,
        require_photo=policy.require_photo,
        require_video=policy.require_video,
        require_evidence_above_minor=policy.require_evidence_above_minor,
        refund_tax_proportionally=policy.refund_tax_proportionally,
        refund_shipping=policy.refund_shipping,
        allow_partial_refunds=policy.allow_partial_refunds,
        max_prior_refund_ratio_pct=policy.max_prior_refund_ratio_pct,
        restricted_product_ids=[UUID(pid) for pid in (policy.restricted_product_ids or [])],
        created_at=policy.created_at,
    )


async def serialize_return_request(
    session: AsyncSession,
    ret: ReturnRequest,
) -> ReturnResponse:
    """Serialize ReturnRequest with its line items."""
    return (await serialize_return_requests(session, [ret]))[0]


async def serialize_return_requests(
    session: AsyncSession, requests: Sequence[ReturnRequest]
) -> list[ReturnResponse]:
    responses: list[ReturnResponse] = []
    for start in range(0, len(requests), _LIST_BATCH_SIZE):
        batch = requests[start : start + _LIST_BATCH_SIZE]
        items = await session.scalars(
            select(ReturnRequestItem)
            .where(ReturnRequestItem.return_request_id.in_([ret.id for ret in batch]))
            .order_by(ReturnRequestItem.created_at, ReturnRequestItem.id)
        )
        grouped: dict[UUID, list[ReturnRequestItem]] = {}
        for item in items:
            grouped.setdefault(item.return_request_id, []).append(item)
        responses.extend(_serialize_return(ret, grouped.get(ret.id, [])) for ret in batch)
    return responses


def _serialize_return(ret: ReturnRequest, items: list[ReturnRequestItem]) -> ReturnResponse:
    return ReturnResponse(
        id=ret.id,
        tenant_id=ret.tenant_id,
        order_id=ret.order_id,
        customer_id=ret.customer_id,
        reason=ret.reason,
        status=ret.status,
        evidence_urls=list(ret.evidence_urls or []),
        items=[
            ReturnItemResponse(
                id=i.id,
                order_item_id=i.order_item_id,
                quantity=i.quantity,
            )
            for i in items
        ],
        created_at=ret.created_at,
        updated_at=ret.updated_at,
    )


async def load_refund_request_response(
    session: AsyncSession,
    req: RefundRequest,
) -> RefundRequestResponse:
    return (await load_refund_request_responses(session, [req]))[0]


async def load_refund_request_responses(
    session: AsyncSession, requests: Sequence[RefundRequest]
) -> list[RefundRequestResponse]:
    """Fetch related records in batches, preserving the caller's request order."""
    responses: list[RefundRequestResponse] = []
    for start in range(0, len(requests), _LIST_BATCH_SIZE):
        batch = requests[start : start + _LIST_BATCH_SIZE]
        ids = [req.id for req in batch]
        decision_query = (
            select(RefundDecisionRecord)
            .where(RefundDecisionRecord.refund_request_id.in_(ids))
            .order_by(
                RefundDecisionRecord.refund_request_id,
                RefundDecisionRecord.created_at.desc(),
                RefundDecisionRecord.id.desc(),
            )
        )
        approvals = await session.scalars(
            select(RefundApproval).where(RefundApproval.refund_request_id.in_(ids))
        )
        execution_query = (
            select(RefundExecution)
            .where(RefundExecution.refund_request_id.in_(ids))
            .order_by(
                RefundExecution.refund_request_id,
                RefundExecution.created_at.desc(),
                RefundExecution.id.desc(),
            )
        )
        if hasattr(postgresql, "distinct_on"):
            decision_query = decision_query.ext(
                postgresql.distinct_on(RefundDecisionRecord.refund_request_id)
            )
            execution_query = execution_query.ext(
                postgresql.distinct_on(RefundExecution.refund_request_id)
            )
        else:  # SQLAlchemy 2.0
            decision_query = decision_query.distinct(RefundDecisionRecord.refund_request_id)
            execution_query = execution_query.distinct(RefundExecution.refund_request_id)
        decisions = await session.scalars(decision_query)
        executions = await session.scalars(execution_query)
        decision_by_id = {d.refund_request_id: d for d in decisions}
        approval_by_id = {a.refund_request_id: a for a in approvals}
        execution_by_id = {e.refund_request_id: e for e in executions}
        responses.extend(
            _serialize_refund_request(
                req,
                decision_by_id.get(req.id),
                approval_by_id.get(req.id),
                execution_by_id.get(req.id),
            )
            for req in batch
        )
    return responses


def _serialize_refund_request(
    req: RefundRequest,
    decision: RefundDecisionRecord | None,
    approval: RefundApproval | None,
    execution: RefundExecution | None,
) -> RefundRequestResponse:
    return RefundRequestResponse(
        id=req.id,
        tenant_id=req.tenant_id,
        order_id=req.order_id,
        customer_id=req.customer_id,
        return_request_id=req.return_request_id,
        policy_id=req.policy_id,
        policy_version=req.policy_version,
        requested_amount_minor=req.requested_amount_minor,
        approved_amount_minor=req.approved_amount_minor,
        currency=req.currency,
        reason=req.reason,
        evidence=dict(req.evidence or {}),
        status=req.status,
        idempotency_key=req.idempotency_key,
        latest_decision=(
            RefundDecisionResponse(
                id=decision.id,
                policy_id=decision.policy_id,
                policy_version=decision.policy_version,
                outcome=decision.outcome,
                eligible=decision.eligible,
                calculated_amount_minor=decision.calculated_amount_minor,
                currency=decision.currency,
                requires_human_approval=decision.requires_human_approval,
                risk_score=decision.risk_score,
                risk_signals=list(decision.risk_signals or []),
                reasons=list(decision.reasons or []),
                rule_ids=list(decision.rule_ids or []),
                created_at=decision.created_at,
            )
            if decision
            else None
        ),
        approval=(
            RefundApprovalResponse(
                id=approval.id,
                reviewer_membership_id=approval.reviewer_membership_id,
                reviewer_user_id=approval.reviewer_user_id,
                decision=approval.decision,
                note=approval.note,
                decided_at=approval.decided_at,
            )
            if approval
            else None
        ),
        latest_execution=(
            RefundExecutionResponse(
                id=execution.id,
                provider=execution.provider,
                provider_refund_id=execution.provider_refund_id,
                amount_minor=execution.amount_minor,
                currency=execution.currency,
                idempotency_key=execution.idempotency_key,
                status=execution.status,
                reconciliation_status=execution.reconciliation_status,
                last_error_code=execution.last_error_code,
                last_error_detail=None,  # Diagnostics belong in the owner/admin operations API.
                submitted_at=execution.submitted_at,
                completed_at=execution.completed_at,
            )
            if execution
            else None
        ),
        created_at=req.created_at,
        updated_at=req.updated_at,
    )


async def get_active_refund_policy(session: AsyncSession, tenant_id: UUID) -> RefundPolicy:
    """Return the active RefundPolicy for the tenant, or raise 500 if missing."""
    policy = (
        await session.execute(
            select(RefundPolicy).where(
                RefundPolicy.tenant_id == tenant_id,
                RefundPolicy.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if policy is None:
        raise AppError(
            code="refund_policy_missing",
            message="No active refund policy is configured for this tenant",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    return policy


async def _get_captured_payment(session: AsyncSession, order_id: UUID) -> PaymentAttempt | None:
    return (
        await session.execute(
            select(PaymentAttempt)
            .where(
                PaymentAttempt.order_id == order_id,
                PaymentAttempt.status == PaymentAttemptStatus.CAPTURED.value,
            )
            .order_by(PaymentAttempt.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _compute_refund_balances(
    session: AsyncSession,
    *,
    payment_attempt_id: UUID,
    exclude_request_id: UUID | None = None,
) -> tuple[int, int]:
    """Return (prior_succeeded_minor, other_pending_minor) for a payment attempt."""
    # Both totals must see the same snapshot when a pending execution succeeds.
    pending: ColumnElement[bool] = RefundExecution.status.in_(
        (
            RefundExecutionStatus.SUBMITTED.value,
            RefundExecutionStatus.PROCESSING.value,
            RefundExecutionStatus.RECONCILIATION_REQUIRED.value,
        )
    )
    if exclude_request_id is not None:
        pending &= RefundExecution.refund_request_id != exclude_request_id
    total = func.sum(RefundExecution.amount_minor)
    succeeded, reserved = (
        await session.execute(
            select(
                total.filter(RefundExecution.status == RefundExecutionStatus.SUCCEEDED.value),
                total.filter(pending),
            ).where(RefundExecution.payment_attempt_id == payment_attempt_id)
        )
    ).one()
    return int(succeeded or 0), int(reserved or 0)


async def returned_quantities(
    session: AsyncSession, order_id: UUID, return_request_id: UUID | None = None
) -> dict[UUID, int]:
    prior_ret_rows = (
        await session.execute(
            select(
                ReturnRequestItem.order_item_id,
                func.coalesce(func.sum(ReturnRequestItem.quantity), 0),
            )
            .join(ReturnRequest, ReturnRequest.id == ReturnRequestItem.return_request_id)
            .where(
                ReturnRequest.order_id == order_id,
                ReturnRequest.id != return_request_id,
                ReturnRequest.status.in_(
                    (ReturnRequestStatus.REQUESTED.value, ReturnRequestStatus.APPROVED.value)
                ),
            )
            .group_by(ReturnRequestItem.order_item_id)
        )
    ).all()
    return {row[0]: int(row[1]) for row in prior_ret_rows}


async def _build_evaluation_input(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    refund_request_id: UUID,
    order: Order,
    policy: RefundPolicy,
    return_request_id: UUID | None,
    requested_amount_minor: int | None,
    requested_currency: str,
    evidence: dict[str, object],
) -> tuple[RefundEvaluationInput, PaymentAttempt | None, int, int]:
    """Assemble deterministic RefundEvaluationInput from DB state."""
    captured_payment = await _get_captured_payment(session, order.id)
    prior_succeeded = 0
    pending_amount = 0
    if captured_payment is not None:
        prior_succeeded, pending_amount = await _compute_refund_balances(
            session,
            payment_attempt_id=captured_payment.id,
            exclude_request_id=refund_request_id,
        )

    # A concurrent execution may have completed since the return was validated.
    blocking: ColumnElement[bool] = RefundRequest.status.in_(_ACTIVE_REFUND_STATUSES)
    if return_request_id is not None:
        blocking |= (RefundRequest.return_request_id == return_request_id) & (
            RefundRequest.status == RefundRequestStatus.SUCCEEDED.value
        )
    duplicate = (
        select(RefundRequest.id)
        .where(
            RefundRequest.order_id == order.id,
            RefundRequest.id != refund_request_id,
            blocking,
        )
        .exists()
    )
    prior_refunds = select(func.count(RefundRequest.id)).where(
        RefundRequest.customer_id == order.customer_id,
        RefundRequest.id != refund_request_id,
        RefundRequest.status == RefundRequestStatus.SUCCEEDED.value,
    )
    orders = select(func.count(Order.id)).where(Order.customer_id == order.customer_id)
    has_duplicate, prior_refund_count, total_order_count = (
        await session.execute(
            select(duplicate, prior_refunds.scalar_subquery(), orders.scalar_subquery())
        )
    ).one()

    order_items = (
        (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id)))
        .scalars()
        .all()
    )

    prev_returned_by_item = await returned_quantities(session, order.id, return_request_id)

    return_items_input: list[PolicyReturnItemInput] = []
    if return_request_id is not None:
        ret_items = (
            (
                await session.execute(
                    select(ReturnRequestItem).where(
                        ReturnRequestItem.return_request_id == return_request_id
                    )
                )
            )
            .scalars()
            .all()
        )
        return_items_input = [
            PolicyReturnItemInput(order_item_id=ri.order_item_id, quantity=ri.quantity)
            for ri in ret_items
        ]

    uploaded_types = (
        tuple(
            await session.scalars(
                select(EvidenceFile.content_type).where(
                    EvidenceFile.tenant_id == tenant_id,
                    EvidenceFile.request_id == refund_request_id,
                )
            )
        )
        if policy.require_photo or policy.require_video
        else ()
    )
    evidence_provided = bool(uploaded_types) or bool(
        evidence.get("urls") or evidence.get("note") or evidence.get("files")
    )
    evidence_consistent = bool(evidence.get("consistent", True))

    eval_input = RefundEvaluationInput(
        tenant_id=tenant_id,
        refund_request_id=refund_request_id,
        request_tenant_id=tenant_id,
        order_tenant_id=order.tenant_id,
        customer_id=order.customer_id,
        order_customer_id=order.customer_id,
        order_status=order.status,
        order_currency=order.currency,
        requested_currency=requested_currency,
        order_created_at=order.created_at,
        evaluated_at=datetime.now(UTC),
        order_subtotal_minor=order.subtotal_minor,
        order_tax_minor=order.tax_minor,
        order_shipping_minor=order.shipping_minor,
        order_total_minor=order.total_minor,
        payment_captured=captured_payment is not None,
        payment_currency=captured_payment.currency if captured_payment else order.currency,
        payment_captured_amount_minor=captured_payment.amount_minor if captured_payment else 0,
        prior_refunded_amount_minor=prior_succeeded,
        pending_refund_amount_minor=pending_amount,
        has_duplicate_active_request=has_duplicate,
        prior_refund_count_for_customer=prior_refund_count,
        total_order_count_for_customer=total_order_count,
        order_items=tuple(
            PolicyOrderItemInput(
                order_item_id=oi.id,
                product_id=oi.product_id,
                unit_price_minor=oi.unit_price_minor,
                quantity_purchased=oi.quantity,
                quantity_previously_returned=prev_returned_by_item.get(oi.id, 0),
                line_total_minor=oi.line_total_minor,
            )
            for oi in order_items
        ),
        return_items=tuple(return_items_input),
        requested_amount_minor=requested_amount_minor,
        uploaded_types=uploaded_types,
        evidence_provided=evidence_provided,
        evidence_consistent=evidence_consistent,
        policy=PolicySnapshotInput(
            policy_id=policy.id,
            version=policy.version,
            auto_refund_threshold_minor=policy.auto_refund_threshold_minor,
            return_window_days=policy.return_window_days,
            require_photo=policy.require_photo,
            require_video=policy.require_video,
            require_evidence_above_minor=policy.require_evidence_above_minor,
            refund_tax_proportionally=policy.refund_tax_proportionally,
            refund_shipping=policy.refund_shipping,
            allow_partial_refunds=policy.allow_partial_refunds,
            max_prior_refund_ratio_pct=policy.max_prior_refund_ratio_pct,
            restricted_product_ids=tuple(
                UUID(pid) for pid in (policy.restricted_product_ids or [])
            ),
        ),
    )
    return eval_input, captured_payment, prior_succeeded, pending_amount


async def preview_refund_eligibility(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    order: Order,
    policy: RefundPolicy,
    return_request_id: UUID | None = None,
    requested_amount_minor: int | None = None,
) -> RefundEligibilityResponse:
    """Read-only deterministic refund eligibility preview for a customer order."""
    eval_input, _cap, _prior, _pending = await _build_evaluation_input(
        session,
        tenant_id=tenant_id,
        refund_request_id=uuid4(),
        order=order,
        policy=policy,
        return_request_id=return_request_id,
        requested_amount_minor=requested_amount_minor,
        requested_currency=order.currency,
        evidence={},
    )
    res = evaluate_refund_policy(eval_input)
    return RefundEligibilityResponse(
        order_id=order.id,
        outcome=res.outcome.value,
        eligible=res.eligible,
        calculated_amount_minor=res.approved_amount_minor,
        remaining_refundable_minor=res.remaining_refundable_minor,
        currency=order.currency,
        requires_human_approval=res.requires_human_approval,
        risk_score=res.risk_score,
        risk_signals=list(res.risk_signals),
        reasons=list(res.reasons),
        rule_ids=list(res.rule_ids),
        policy_version=res.policy_version,
    )


async def build_refund_timeline(
    session: AsyncSession,
    req: RefundRequest,
) -> RefundTimelineResponse:
    """Build sanitized chronological timeline for a refund request."""
    events: list[RefundTimelineEventResponse] = [
        RefundTimelineEventResponse(
            timestamp=req.created_at,
            event_type="refund_request.submitted",
            summary="Refund request submitted",
            details={"currency": req.currency, "policy_version": req.policy_version},
        )
    ]

    decisions = (
        (
            await session.execute(
                select(RefundDecisionRecord).where(RefundDecisionRecord.refund_request_id == req.id)
            )
        )
        .scalars()
        .all()
    )
    for dec in decisions:
        events.append(
            RefundTimelineEventResponse(
                timestamp=dec.created_at,
                event_type="policy.evaluated",
                summary=f"Policy evaluation outcome: {dec.outcome}",
                details={
                    "outcome": dec.outcome,
                    "calculated_amount_minor": dec.calculated_amount_minor,
                    "risk_score": dec.risk_score,
                },
            )
        )

    approval = (
        await session.execute(
            select(RefundApproval).where(RefundApproval.refund_request_id == req.id)
        )
    ).scalar_one_or_none()
    if approval is not None:
        events.append(
            RefundTimelineEventResponse(
                timestamp=approval.decided_at,
                event_type=f"approval.{approval.decision}",
                summary=f"Reviewer {approval.decision} refund request",
                details={"note": approval.note},
            )
        )

    executions = (
        (
            await session.execute(
                select(RefundExecution).where(RefundExecution.refund_request_id == req.id)
            )
        )
        .scalars()
        .all()
    )
    for exe in executions:
        events.append(
            RefundTimelineEventResponse(
                timestamp=exe.completed_at or exe.submitted_at or exe.created_at,
                event_type=f"execution.{exe.status}",
                summary=f"Refund execution status: {exe.status}",
                details={
                    "amount_minor": exe.amount_minor,
                    "currency": exe.currency,
                    "reconciliation_status": exe.reconciliation_status,
                },
            )
        )

    events.sort(key=lambda e: e.timestamp)
    return RefundTimelineResponse(
        refund_request_id=req.id,
        current_status=req.status,
        events=events,
    )


async def evaluate_and_route_refund_request(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    refund_request: RefundRequest,
    order: Order,
    policy: RefundPolicy,
    payment_adapter: PaymentProviderAdapter,
) -> RefundRequest:
    """Run deterministic policy evaluation, record decision, and route or auto-execute."""
    eval_input, captured_payment, prior_succeeded, pending_amount = await _build_evaluation_input(
        session,
        tenant_id=tenant_id,
        refund_request_id=refund_request.id,
        order=order,
        policy=policy,
        return_request_id=refund_request.return_request_id,
        requested_amount_minor=refund_request.requested_amount_minor,
        requested_currency=refund_request.currency,
        evidence=dict(refund_request.evidence or {}),
    )

    result = evaluate_refund_policy(eval_input)

    decision_record = RefundDecisionRecord(
        id=uuid4(),
        tenant_id=tenant_id,
        refund_request_id=refund_request.id,
        policy_id=policy.id,
        policy_version=policy.version,
        outcome=result.outcome.value,
        eligible=result.eligible,
        calculated_amount_minor=result.approved_amount_minor,
        currency=refund_request.currency,
        requires_human_approval=result.requires_human_approval,
        risk_score=result.risk_score,
        risk_signals=list(result.risk_signals),
        reasons=list(result.reasons),
        rule_ids=list(result.rule_ids),
        evaluation_snapshot={
            "order_total_minor": order.total_minor,
            "prior_refunded_amount_minor": prior_succeeded,
            "pending_refund_amount_minor": pending_amount,
            "remaining_refundable_minor": result.remaining_refundable_minor,
        },
    )
    session.add(decision_record)

    outcome_to_status = {
        RefundPolicyOutcome.AUTO_APPROVED: RefundRequestStatus.APPROVED.value,
        RefundPolicyOutcome.AWAITING_HUMAN_APPROVAL: (
            RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value
        ),
        RefundPolicyOutcome.NEEDS_INFORMATION: RefundRequestStatus.NEEDS_INFORMATION.value,
        RefundPolicyOutcome.RISK_REVIEW: RefundRequestStatus.RISK_REVIEW.value,
        RefundPolicyOutcome.REJECTED: RefundRequestStatus.REJECTED.value,
    }
    target_status = outcome_to_status[result.outcome]
    if can_transition_refund_request(refund_request.status, target_status):
        refund_request.status = target_status
    if result.eligible:
        refund_request.approved_amount_minor = result.approved_amount_minor

    session.add(
        AuditLog(
            id=uuid4(),
            tenant_id=tenant_id,
            actor_user_id=None,
            action="refund_request.evaluated",
            resource_type="refund_request",
            resource_id=str(refund_request.id),
            details={
                "outcome": result.outcome.value,
                "policy_version": policy.version,
                "calculated_amount_minor": result.approved_amount_minor,
                "risk_score": result.risk_score,
            },
        )
    )
    await session.flush()

    customer = (
        await session.execute(select(Customer).where(Customer.id == refund_request.customer_id))
    ).scalar_one_or_none()
    if customer is not None and customer.user_id is not None:
        if result.outcome == RefundPolicyOutcome.NEEDS_INFORMATION:
            await enqueue_notification(
                session,
                tenant_id=tenant_id,
                recipient_user_id=customer.user_id,
                event_type=NotificationEventType.ADDITIONAL_INFO_REQUESTED,
                idempotency_key=f"notif:{refund_request.id}:needs_info:{decision_record.id}",
                payload={
                    "refund_request_id": str(refund_request.id),
                    "status": refund_request.status,
                },
            )
        else:
            await enqueue_notification(
                session,
                tenant_id=tenant_id,
                recipient_user_id=customer.user_id,
                event_type=NotificationEventType.REFUND_REQUEST_RECEIVED,
                idempotency_key=f"notif:{refund_request.id}:received",
                payload={
                    "refund_request_id": str(refund_request.id),
                    "status": refund_request.status,
                },
            )

    if result.outcome == RefundPolicyOutcome.AUTO_APPROVED:
        assert captured_payment is not None
        now = datetime.now(UTC)
        auth = RefundAuthorization(
            id=uuid4(),
            tenant_id=tenant_id,
            refund_request_id=refund_request.id,
            payment_attempt_id=captured_payment.id,
            authorized_amount_minor=result.approved_amount_minor,
            currency=refund_request.currency,
            decision=result.outcome.value,
            policy_version=policy.version,
            approval_id=None,
            status=RefundAuthorizationStatus.ACTIVE.value,
            expires_at=now + timedelta(minutes=AUTHORIZATION_TTL_MINUTES),
        )
        session.add(auth)
        await session.flush()
        await execute_authorized_refund(
            session,
            tenant_id=tenant_id,
            refund_request_id=refund_request.id,
            payment_adapter=payment_adapter,
        )

    await session.refresh(refund_request)
    return refund_request


def _refund_key(req: RefundRequest, payment: PaymentAttempt) -> str:
    if payment.provider != "razorpay":
        return f"refund:{req.id}"
    # Stable even if a lost DB commit causes the same client request to be recreated.
    return f"refund_{uuid5(req.tenant_id, f'{payment.id}:{req.idempotency_key}').hex}"


async def _submit_refund(
    adapter: PaymentProviderAdapter, execution: RefundExecution, payment_id: str
) -> RefundOrderResult:
    # Only immutable fields. A replay must send the identical amount, speed and key.
    return await adapter.create_refund(
        provider_payment_id=payment_id,
        amount_minor=execution.amount_minor,
        currency=execution.currency,
        idempotency_key=execution.idempotency_key,
    )


async def execute_authorized_refund(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    refund_request_id: UUID,
    payment_adapter: PaymentProviderAdapter,
) -> RefundExecution:
    """Mandatory execution boundary: revalidate authorization & balance under row locks."""
    req = (
        await session.execute(
            select(RefundRequest)
            .where(
                RefundRequest.id == refund_request_id,
                RefundRequest.tenant_id == tenant_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if req is None:
        raise AppError(
            code="refund_request_not_found",
            message="Refund request not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    if req.status != RefundRequestStatus.APPROVED.value:
        raise AppError(
            code="invalid_refund_state",
            message=f"Refund request in status '{req.status}' cannot be executed",
            status_code=status.HTTP_409_CONFLICT,
        )

    auth = (
        await session.execute(
            select(RefundAuthorization)
            .where(
                RefundAuthorization.refund_request_id == req.id,
                RefundAuthorization.tenant_id == tenant_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if auth is None or auth.status != RefundAuthorizationStatus.ACTIVE.value:
        raise AppError(
            code="authorization_invalid",
            message="No active one-time refund authorization exists",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    now = datetime.now(UTC)
    if auth.consumed_at is not None or auth.expires_at <= now:
        auth.status = RefundAuthorizationStatus.EXPIRED.value
        await session.flush()
        raise AppError(
            code="authorization_expired",
            message="Refund authorization has expired or was already consumed",
            status_code=status.HTTP_409_CONFLICT,
        )

    decision = (
        await session.execute(
            select(RefundDecisionRecord)
            .where(RefundDecisionRecord.refund_request_id == req.id)
            .order_by(RefundDecisionRecord.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if decision is None or not decision.eligible:
        raise AppError(
            code="decision_invalid",
            message="Refund request lacks an eligible deterministic decision record",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    if decision.requires_human_approval:
        approval = (
            await session.execute(
                select(RefundApproval).where(
                    RefundApproval.refund_request_id == req.id,
                    RefundApproval.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if (
            approval is None
            or approval.decision != RefundApprovalDecision.APPROVED.value
            or auth.approval_id != approval.id
        ):
            raise AppError(
                code="human_approval_required",
                message="Authorized human reviewer approval is required before execution",
                status_code=status.HTTP_403_FORBIDDEN,
            )

    payment = (
        await session.execute(
            select(PaymentAttempt)
            .where(
                PaymentAttempt.id == auth.payment_attempt_id,
                PaymentAttempt.order_id == req.order_id,
                PaymentAttempt.tenant_id == tenant_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if (
        payment is None
        or payment.status != PaymentAttemptStatus.CAPTURED.value
        or not payment.provider_payment_id
    ):
        raise AppError(
            code="payment_not_captured",
            message="Captured payment record with provider_payment_id is required",
            status_code=status.HTTP_409_CONFLICT,
        )

    if payment.provider != payment_adapter.provider_name:
        raise AppError(
            code="payment_provider_mismatch",
            message="The original payment provider is not active",
            status_code=status.HTTP_409_CONFLICT,
        )

    if (
        auth.currency != payment.currency
        or auth.currency != req.currency
        or req.approved_amount_minor != auth.authorized_amount_minor
    ):
        raise AppError(
            code="authorization_mismatch",
            message="Authorized amount or currency does not match request/payment",
            status_code=status.HTTP_409_CONFLICT,
        )

    prior_succeeded, pending_amount = await _compute_refund_balances(
        session,
        payment_attempt_id=payment.id,
        exclude_request_id=req.id,
    )
    remaining = payment.amount_minor - prior_succeeded - pending_amount
    if auth.authorized_amount_minor > remaining:
        raise AppError(
            code="exceeds_refundable_balance",
            message="Authorized amount exceeds remaining refundable balance",
            status_code=status.HTTP_409_CONFLICT,
        )

    exec_idempotency_key = _refund_key(req, payment)
    existing_exec = (
        await session.execute(
            select(RefundExecution).where(RefundExecution.refund_request_id == req.id)
        )
    ).scalar_one_or_none()
    if existing_exec is not None:
        return existing_exec

    # Consume one-time authorization and create durable execution record
    auth.status = RefundAuthorizationStatus.CONSUMED.value
    auth.consumed_at = now
    req.status = RefundRequestStatus.PROCESSING.value

    execution = RefundExecution(
        id=uuid4(),
        tenant_id=tenant_id,
        refund_request_id=req.id,
        authorization_id=auth.id,
        payment_attempt_id=payment.id,
        provider=payment.provider,
        amount_minor=auth.authorized_amount_minor,
        currency=auth.currency,
        idempotency_key=exec_idempotency_key,
        status=RefundExecutionStatus.SUBMITTED.value,
        reconciliation_status=ReconciliationStatus.PENDING.value,
        submitted_at=now,
    )
    session.add(execution)
    await session.flush()

    try:
        provider_res = await _submit_refund(payment_adapter, execution, payment.provider_payment_id)
        execution.provider_refund_id = provider_res.provider_refund_id
        execution.status = provider_res.status.value
        if provider_res.status == RefundExecutionStatus.SUCCEEDED:
            execution.reconciliation_status = ReconciliationStatus.RECONCILED.value
            execution.completed_at = datetime.now(UTC)
            req.status = RefundRequestStatus.SUCCEEDED.value
        elif provider_res.status == RefundExecutionStatus.FAILED:
            execution.reconciliation_status = ReconciliationStatus.NOT_NEEDED.value
            execution.last_error_code = "refund_failed"
            execution.last_error_detail = "Check the failed refund with the payment provider."
            execution.completed_at = datetime.now(UTC)
            req.status = RefundRequestStatus.FAILED.value
        else:
            execution.reconciliation_status = ReconciliationStatus.PENDING.value
            req.status = RefundRequestStatus.PROCESSING.value
    except PaymentOutcomeUnknown as exc:
        execution.status = RefundExecutionStatus.RECONCILIATION_REQUIRED.value
        execution.reconciliation_status = ReconciliationStatus.PENDING.value
        if exc.code == "refund_review_required":
            execution.reconciliation_status = ReconciliationStatus.DISCREPANCY.value
        execution.last_error_code = exc.code
        execution.last_error_detail = exc.message
        req.status = RefundRequestStatus.RECONCILIATION_REQUIRED.value
    except PaymentProviderError as exc:
        execution.status = RefundExecutionStatus.FAILED.value
        execution.reconciliation_status = ReconciliationStatus.NOT_NEEDED.value
        execution.last_error_code = exc.code
        execution.last_error_detail = exc.message
        execution.completed_at = datetime.now(UTC)
        req.status = RefundRequestStatus.FAILED.value

    session.add(
        AuditLog(
            id=uuid4(),
            tenant_id=tenant_id,
            actor_user_id=None,
            action="refund_execution.recorded",
            resource_type="refund_execution",
            resource_id=str(execution.id),
            details={
                "refund_request_id": str(req.id),
                "status": execution.status,
                "reconciliation_status": execution.reconciliation_status,
                "amount_minor": execution.amount_minor,
            },
        )
    )
    await session.flush()
    metrics_registry.inc(f"refund_executions_{execution.status}_total")

    customer = (
        await session.execute(select(Customer).where(Customer.id == req.customer_id))
    ).scalar_one_or_none()
    if customer is not None and customer.user_id is not None:
        if execution.status == RefundExecutionStatus.SUCCEEDED.value:
            await enqueue_notification(
                session,
                tenant_id=tenant_id,
                recipient_user_id=customer.user_id,
                event_type=NotificationEventType.REFUND_EXECUTED,
                idempotency_key=f"notif:{req.id}:executed:{execution.id}",
                payload={
                    "refund_request_id": str(req.id),
                    "status": execution.status,
                    "amount_minor": execution.amount_minor,
                    "currency": execution.currency,
                },
            )
        elif execution.status == RefundExecutionStatus.RECONCILIATION_REQUIRED.value:
            await enqueue_notification(
                session,
                tenant_id=tenant_id,
                recipient_user_id=customer.user_id,
                event_type=NotificationEventType.RECONCILIATION_PENDING,
                idempotency_key=f"notif:{req.id}:reconcile:{execution.id}",
                payload={
                    "refund_request_id": str(req.id),
                    "status": execution.status,
                },
            )

    await session.refresh(execution)
    return execution


async def reconcile_pending_refund_executions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    payment_adapter: PaymentProviderAdapter,
) -> list[RefundExecution]:
    """Reconcile in-flight or timed-out refund executions without blind duplicate retries."""
    pending = (
        (
            await session.execute(
                select(RefundExecution)
                .where(
                    RefundExecution.tenant_id == tenant_id,
                    RefundExecution.provider == payment_adapter.provider_name,
                    RefundExecution.reconciliation_status == ReconciliationStatus.PENDING.value,
                    RefundExecution.status.in_(
                        (
                            RefundExecutionStatus.SUBMITTED.value,
                            RefundExecutionStatus.PROCESSING.value,
                            RefundExecutionStatus.RECONCILIATION_REQUIRED.value,
                        )
                    ),
                )
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )

    updated: list[RefundExecution] = []
    for execution in pending:
        req = (
            await session.execute(
                select(RefundRequest)
                .where(RefundRequest.id == execution.refund_request_id)
                .with_for_update()
            )
        ).scalar_one()

        payment = (
            await session.execute(
                select(PaymentAttempt).where(
                    PaymentAttempt.id == execution.payment_attempt_id,
                    PaymentAttempt.tenant_id == tenant_id,
                )
            )
        ).scalar_one()
        if not payment.provider_payment_id or payment.provider != execution.provider:
            continue

        try:
            if execution.provider_refund_id:
                result = await payment_adapter.fetch_refund_status(
                    provider_refund_id=execution.provider_refund_id,
                    provider_payment_id=payment.provider_payment_id,
                )
                resolved = result.status
            else:
                # Old Razorpay POSTs lacked a working idempotency header. Sending a
                # corrected key now could duplicate an already accepted refund.
                if execution.idempotency_key != _refund_key(req, payment):
                    execution.reconciliation_status = ReconciliationStatus.DISCREPANCY.value
                    execution.last_error_code = "refund_review_required"
                    execution.last_error_detail = (
                        "Verify the original refund manually before any further action."
                    )
                    continue
                submitted = await _submit_refund(
                    payment_adapter, execution, payment.provider_payment_id
                )
                execution.provider_refund_id = submitted.provider_refund_id
                resolved = submitted.status
        except PaymentProviderError as exc:
            # A later rejection cannot establish that the original POST failed.
            execution.last_error_code = exc.code
            execution.last_error_detail = exc.message
            if exc.code == "refund_review_required" or (
                not execution.provider_refund_id and not isinstance(exc, PaymentOutcomeUnknown)
            ):
                execution.reconciliation_status = ReconciliationStatus.DISCREPANCY.value
            continue

        execution.status = resolved.value
        execution.last_error_code = None
        execution.last_error_detail = None
        if resolved in (RefundExecutionStatus.SUCCEEDED, RefundExecutionStatus.FAILED):
            execution.reconciliation_status = ReconciliationStatus.RECONCILED.value
            execution.completed_at = datetime.now(UTC)
            if resolved == RefundExecutionStatus.SUCCEEDED:
                req.status = RefundRequestStatus.SUCCEEDED.value
            else:
                req.status = RefundRequestStatus.FAILED.value
                execution.last_error_code = "refund_failed"
                execution.last_error_detail = "Check the failed refund with the payment provider."
            updated.append(execution)
        else:
            req.status = RefundRequestStatus.PROCESSING.value

    await session.flush()
    return updated
