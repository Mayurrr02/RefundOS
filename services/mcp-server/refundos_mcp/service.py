"""MCP tool domain service layer delegating to RefundOS backend models & services."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from refundos_api.errors import AppError
from refundos_api.payments import PaymentProviderAdapter
from refundos_api.routers.commerce_helpers import load_order_response, load_orders_for_scope
from refundos_api.services import (
    evaluate_and_route_refund_request,
    get_active_refund_policy,
    load_refund_request_response,
    serialize_return_request,
)
from refundos_database import (
    AuditLog,
    MembershipRole,
    MembershipStatus,
    Order,
    OrderItem,
    PaymentAttempt,
    PaymentAttemptStatus,
    RefundApproval,
    RefundDecisionRecord,
    RefundExecution,
    RefundExecutionStatus,
    RefundPolicy,
    RefundRequest,
    RefundRequestStatus,
    ReturnRequest,
    ReturnRequestItem,
    ReturnRequestStatus,
    TenantMembership,
    can_transition_refund_request,
)
from refundos_policy_engine import (
    PolicyOrderItemInput,
    PolicyReturnItemInput,
    PolicySnapshotInput,
    RefundEvaluationInput,
    evaluate_refund_policy,
)
from refundos_shared_schemas import (
    OrderResponse,
    RefundRequestResponse,
    ReturnResponse,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_mcp.auth import MCPCallerContext, MCPPermissionError, MCPToolError
from refundos_mcp.schemas import (
    CheckRefundEligibilityInput,
    CreateRefundRequestInput,
    CreateReturnRequestInput,
    EligibilityOutput,
    RefundTimelineOutput,
    ReviewerAvailabilityItem,
    ReviewerAvailabilityOutput,
    SubmitRefundInfoInput,
    TimelineEvent,
)

_STAFF_ROLES = frozenset(
    {
        MembershipRole.OWNER.value,
        MembershipRole.ADMIN.value,
        MembershipRole.REFUND_REVIEWER.value,
    }
)

_ACTIVE_REFUND_STATUSES = (
    RefundRequestStatus.SUBMITTED.value,
    RefundRequestStatus.NEEDS_INFORMATION.value,
    RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
    RefundRequestStatus.RISK_REVIEW.value,
    RefundRequestStatus.APPROVED.value,
    RefundRequestStatus.PROCESSING.value,
    RefundRequestStatus.RECONCILIATION_REQUIRED.value,
)


def _require_staff(ctx: MCPCallerContext) -> None:
    if ctx.is_customer_mode or ctx.actor_role not in _STAFF_ROLES:
        raise MCPPermissionError("Staff role (owner, admin, or refund_reviewer) required")


async def _load_scoped_order(
    session: AsyncSession,
    ctx: MCPCallerContext,
    order_id: UUID,
    *,
    for_update: bool = False,
) -> Order:
    stmt = select(Order).where(Order.id == order_id)
    if ctx.is_customer_mode:
        stmt = stmt.where(Order.customer_id == ctx.customer_id)
    if for_update:
        stmt = stmt.with_for_update()
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise MCPToolError("Order not found or not accessible")
    return order


# ---------------------------------------------------------------------------
# 1. Orders & Payment Info
# ---------------------------------------------------------------------------


async def svc_list_orders(
    session: AsyncSession,
    ctx: MCPCallerContext,
    *,
    limit: int = 20,
) -> list[OrderResponse]:
    """List orders scoped to the caller (customer's own orders or tenant orders for staff)."""
    if ctx.is_customer_mode:
        orders = await load_orders_for_scope(session, customer_id=ctx.customer_id)
        return orders[:limit]
    _require_staff(ctx)
    orders = await load_orders_for_scope(session)
    return orders[:limit]


async def svc_get_order_details(
    session: AsyncSession,
    ctx: MCPCallerContext,
    *,
    order_id: UUID,
) -> OrderResponse:
    """Get order details including items and payment attempts."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)
    order = await _load_scoped_order(session, ctx, order_id)
    return await load_order_response(session, order)


# ---------------------------------------------------------------------------
# 2. Refund Eligibility & Calculation (Read-Only)
# ---------------------------------------------------------------------------


async def svc_check_refund_eligibility(
    session: AsyncSession,
    ctx: MCPCallerContext,
    inp: CheckRefundEligibilityInput,
) -> EligibilityOutput:
    """Read-only deterministic refund eligibility and amount calculation."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)
    order = await _load_scoped_order(session, ctx, inp.order_id)
    policy = await get_active_refund_policy(session, ctx.tenant_id)

    captured_payment = (
        await session.execute(
            select(PaymentAttempt)
            .where(
                PaymentAttempt.order_id == order.id,
                PaymentAttempt.status == PaymentAttemptStatus.CAPTURED.value,
            )
            .order_by(PaymentAttempt.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    prior_succeeded = 0
    pending_amount = 0
    if captured_payment is not None:
        prior_succeeded = int(
            (
                await session.execute(
                    select(func.coalesce(func.sum(RefundExecution.amount_minor), 0)).where(
                        RefundExecution.payment_attempt_id == captured_payment.id,
                        RefundExecution.status == RefundExecutionStatus.SUCCEEDED.value,
                    )
                )
            ).scalar_one()
        )
        pending_amount = int(
            (
                await session.execute(
                    select(func.coalesce(func.sum(RefundExecution.amount_minor), 0)).where(
                        RefundExecution.payment_attempt_id == captured_payment.id,
                        RefundExecution.status.in_(
                            (
                                RefundExecutionStatus.SUBMITTED.value,
                                RefundExecutionStatus.PROCESSING.value,
                                RefundExecutionStatus.RECONCILIATION_REQUIRED.value,
                            )
                        ),
                    )
                )
            ).scalar_one()
        )

    dup_count = int(
        (
            await session.execute(
                select(func.count(RefundRequest.id)).where(
                    RefundRequest.order_id == order.id,
                    RefundRequest.status.in_(_ACTIVE_REFUND_STATUSES),
                )
            )
        ).scalar_one()
    )
    prior_refund_count = int(
        (
            await session.execute(
                select(func.count(RefundRequest.id)).where(
                    RefundRequest.customer_id == order.customer_id,
                    RefundRequest.status == RefundRequestStatus.SUCCEEDED.value,
                )
            )
        ).scalar_one()
    )
    total_order_count = int(
        (
            await session.execute(
                select(func.count(Order.id)).where(Order.customer_id == order.customer_id)
            )
        ).scalar_one()
    )
    order_items = (
        (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id)))
        .scalars()
        .all()
    )

    return_items_input: list[PolicyReturnItemInput] = []
    if inp.return_request_id is not None:
        ret = (
            await session.execute(
                select(ReturnRequest).where(
                    ReturnRequest.id == inp.return_request_id,
                    ReturnRequest.order_id == order.id,
                )
            )
        ).scalar_one_or_none()
        if ret is None:
            raise MCPToolError("Return request not found for this order")
        ret_items = (
            (
                await session.execute(
                    select(ReturnRequestItem).where(ReturnRequestItem.return_request_id == ret.id)
                )
            )
            .scalars()
            .all()
        )
        return_items_input = [
            PolicyReturnItemInput(order_item_id=ri.order_item_id, quantity=ri.quantity)
            for ri in ret_items
        ]

    evidence_provided = bool(
        inp.evidence.get("urls") or inp.evidence.get("note") or inp.evidence.get("files")
    )
    evidence_consistent = bool(inp.evidence.get("consistent", True))

    result = evaluate_refund_policy(
        RefundEvaluationInput(
            tenant_id=ctx.tenant_id,
            refund_request_id=uuid4(),
            request_tenant_id=ctx.tenant_id,
            order_tenant_id=order.tenant_id,
            customer_id=order.customer_id,
            order_customer_id=order.customer_id,
            order_status=order.status,
            order_currency=order.currency,
            requested_currency=inp.currency,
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
            has_duplicate_active_request=dup_count > 0,
            prior_refund_count_for_customer=prior_refund_count,
            total_order_count_for_customer=total_order_count,
            order_items=tuple(
                PolicyOrderItemInput(
                    order_item_id=oi.id,
                    product_id=oi.product_id,
                    unit_price_minor=oi.unit_price_minor,
                    quantity_purchased=oi.quantity,
                    quantity_previously_returned=0,
                    line_total_minor=oi.line_total_minor,
                )
                for oi in order_items
            ),
            return_items=tuple(return_items_input),
            requested_amount_minor=inp.requested_amount_minor,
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
    )

    return EligibilityOutput(
        order_id=order.id,
        outcome=result.outcome.value,
        eligible=result.eligible,
        calculated_amount_minor=result.approved_amount_minor,
        remaining_refundable_minor=result.remaining_refundable_minor,
        currency=inp.currency,
        requires_human_approval=result.requires_human_approval,
        risk_score=result.risk_score,
        risk_signals=list(result.risk_signals),
        reasons=list(result.reasons),
        rule_ids=list(result.rule_ids),
        policy_version=result.policy_version,
    )


# ---------------------------------------------------------------------------
# 3. Refund Request Creation & Status
# ---------------------------------------------------------------------------


async def svc_create_refund_request(
    session: AsyncSession,
    ctx: MCPCallerContext,
    inp: CreateRefundRequestInput,
    payment_adapter: PaymentProviderAdapter,
) -> RefundRequestResponse:
    """Create (or idempotently replay) a refund request via backend domain service."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)

    existing = (
        await session.execute(
            select(RefundRequest).where(RefundRequest.idempotency_key == inp.idempotency_key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        if ctx.is_customer_mode and existing.customer_id != ctx.customer_id:
            raise MCPPermissionError("Idempotency key belongs to another customer")
        return await load_refund_request_response(session, existing)

    order = await _load_scoped_order(session, ctx, inp.order_id, for_update=True)
    if inp.return_request_id is not None:
        ret = (
            await session.execute(
                select(ReturnRequest).where(
                    ReturnRequest.id == inp.return_request_id,
                    ReturnRequest.order_id == order.id,
                )
            )
        ).scalar_one_or_none()
        if ret is None:
            raise MCPToolError("Return request not found for this order")

    policy = await get_active_refund_policy(session, ctx.tenant_id)
    req = RefundRequest(
        id=uuid4(),
        tenant_id=ctx.tenant_id,
        order_id=order.id,
        customer_id=order.customer_id,
        return_request_id=inp.return_request_id,
        policy_id=policy.id,
        policy_version=policy.version,
        requested_amount_minor=inp.requested_amount_minor,
        currency=inp.currency,
        reason=inp.reason.strip(),
        evidence={k: v for k, v in inp.evidence.items() if k != "files"},
        status=RefundRequestStatus.SUBMITTED.value,
        idempotency_key=inp.idempotency_key,
    )
    session.add(req)
    await session.flush()

    try:
        await evaluate_and_route_refund_request(
            session,
            tenant_id=ctx.tenant_id,
            refund_request=req,
            order=order,
            policy=policy,
            payment_adapter=payment_adapter,
        )
    except AppError as exc:
        raise MCPToolError(exc.message) from exc

    return await load_refund_request_response(session, req)


async def svc_get_refund_request_status(
    session: AsyncSession,
    ctx: MCPCallerContext,
    *,
    refund_request_id: UUID,
) -> RefundRequestResponse:
    """Fetch refund request status, decision, approval, and execution summary."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)
    stmt = select(RefundRequest).where(RefundRequest.id == refund_request_id)
    if ctx.is_customer_mode:
        stmt = stmt.where(RefundRequest.customer_id == ctx.customer_id)
    req = (await session.execute(stmt)).scalar_one_or_none()
    if req is None:
        raise MCPToolError("Refund request not found or not accessible")
    return await load_refund_request_response(session, req)


# ---------------------------------------------------------------------------
# 4. Return Request Management
# ---------------------------------------------------------------------------


async def svc_create_return_request(
    session: AsyncSession,
    ctx: MCPCallerContext,
    inp: CreateReturnRequestInput,
) -> ReturnResponse:
    """Create a return request for a customer-owned order."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)
    order = await _load_scoped_order(session, ctx, inp.order_id)
    order_items = (
        (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id)))
        .scalars()
        .all()
    )
    items_by_id = {oi.id: oi for oi in order_items}

    ret_id = uuid4()
    ret = ReturnRequest(
        id=ret_id,
        tenant_id=ctx.tenant_id,
        order_id=order.id,
        customer_id=order.customer_id,
        reason=inp.reason.strip(),
        status=ReturnRequestStatus.REQUESTED.value,
        evidence_urls=list(inp.evidence_urls),
    )
    session.add(ret)

    seen_oi: set[UUID] = set()
    for item in inp.items:
        if item.order_item_id in seen_oi:
            raise MCPToolError("Duplicate order_item_id in return request")
        seen_oi.add(item.order_item_id)
        oi = items_by_id.get(item.order_item_id)
        if oi is None:
            raise MCPToolError("Order item does not belong to this order")
        if item.quantity > oi.quantity:
            raise MCPToolError("Return quantity exceeds purchased quantity")
        session.add(
            ReturnRequestItem(
                id=uuid4(),
                tenant_id=ctx.tenant_id,
                return_request_id=ret_id,
                order_item_id=item.order_item_id,
                quantity=item.quantity,
            )
        )

    await session.flush()
    await session.refresh(ret)
    return await serialize_return_request(session, ret)


async def svc_get_return_request(
    session: AsyncSession,
    ctx: MCPCallerContext,
    *,
    return_request_id: UUID,
) -> ReturnResponse:
    """Get a return request scoped to the caller."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)
    stmt = select(ReturnRequest).where(ReturnRequest.id == return_request_id)
    if ctx.is_customer_mode:
        stmt = stmt.where(ReturnRequest.customer_id == ctx.customer_id)
    ret = (await session.execute(stmt)).scalar_one_or_none()
    if ret is None:
        raise MCPToolError("Return request not found or not accessible")
    return await serialize_return_request(session, ret)


# ---------------------------------------------------------------------------
# 5. Evidence & Additional Info
# ---------------------------------------------------------------------------


async def svc_submit_refund_information(
    session: AsyncSession,
    ctx: MCPCallerContext,
    inp: SubmitRefundInfoInput,
    payment_adapter: PaymentProviderAdapter,
) -> RefundRequestResponse:
    """Submit additional evidence for a needs_information refund request and re-evaluate."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)
    stmt = select(RefundRequest).where(RefundRequest.id == inp.refund_request_id).with_for_update()
    if ctx.is_customer_mode:
        stmt = stmt.where(RefundRequest.customer_id == ctx.customer_id)
    req = (await session.execute(stmt)).scalar_one_or_none()
    if req is None:
        raise MCPToolError("Refund request not found or not accessible")
    if req.status != RefundRequestStatus.NEEDS_INFORMATION.value:
        raise MCPToolError(
            "Additional information can only be submitted for needs_information requests"
        )

    merged = dict(req.evidence or {})
    merged.update({k: v for k, v in inp.evidence.items() if k != "files"})
    if inp.note:
        merged["note"] = inp.note
    req.evidence = merged

    order = (await session.execute(select(Order).where(Order.id == req.order_id))).scalar_one()
    policy = (
        await session.execute(select(RefundPolicy).where(RefundPolicy.id == req.policy_id))
    ).scalar_one()

    _ = can_transition_refund_request  # imported for domain consistency
    await evaluate_and_route_refund_request(
        session,
        tenant_id=ctx.tenant_id,
        refund_request=req,
        order=order,
        policy=policy,
        payment_adapter=payment_adapter,
    )
    return await load_refund_request_response(session, req)


# ---------------------------------------------------------------------------
# 6. Approval Queue & Case Details (Strictly Read-Only, Staff Only)
# ---------------------------------------------------------------------------


async def svc_list_pending_approvals(
    session: AsyncSession,
    ctx: MCPCallerContext,
) -> list[RefundRequestResponse]:
    """Read-only list of refund requests awaiting human approval or risk review."""
    _require_staff(ctx)
    reqs = (
        (
            await session.execute(
                select(RefundRequest)
                .where(
                    RefundRequest.status.in_(
                        (
                            RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
                            RefundRequestStatus.RISK_REVIEW.value,
                        )
                    )
                )
                .order_by(RefundRequest.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return [await load_refund_request_response(session, r) for r in reqs]


async def svc_get_approval_case_details(
    session: AsyncSession,
    ctx: MCPCallerContext,
    *,
    refund_request_id: UUID,
) -> RefundRequestResponse:
    """Read-only approval case details for staff reviewers."""
    _require_staff(ctx)
    req = (
        await session.execute(select(RefundRequest).where(RefundRequest.id == refund_request_id))
    ).scalar_one_or_none()
    if req is None:
        raise MCPToolError("Approval case not found")
    return await load_refund_request_response(session, req)


# ---------------------------------------------------------------------------
# 7. Reviewer Availability
# ---------------------------------------------------------------------------


async def svc_get_reviewer_availability(
    session: AsyncSession,
    ctx: MCPCallerContext,
) -> ReviewerAvailabilityOutput:
    """Return active reviewer memberships and pending approval queue count."""
    _require_staff(ctx)
    members = (
        (
            await session.execute(
                select(TenantMembership).where(
                    TenantMembership.status == MembershipStatus.ACTIVE.value,
                    TenantMembership.role.in_(tuple(_STAFF_ROLES)),
                )
            )
        )
        .scalars()
        .all()
    )
    pending_count = int(
        (
            await session.execute(
                select(func.count(RefundRequest.id)).where(
                    RefundRequest.status.in_(
                        (
                            RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
                            RefundRequestStatus.RISK_REVIEW.value,
                        )
                    )
                )
            )
        ).scalar_one()
    )
    return ReviewerAvailabilityOutput(
        active_reviewers=[
            ReviewerAvailabilityItem(
                membership_id=m.id,
                user_id=m.user_id,
                role=m.role,
                status=m.status,
            )
            for m in members
        ],
        pending_approval_count=pending_count,
    )


# ---------------------------------------------------------------------------
# 8. Refund Timeline & Status
# ---------------------------------------------------------------------------


async def svc_get_refund_timeline(
    session: AsyncSession,
    ctx: MCPCallerContext,
    *,
    refund_request_id: UUID,
) -> RefundTimelineOutput:
    """Return chronological audit & lifecycle timeline for a refund request."""
    if not ctx.is_customer_mode:
        _require_staff(ctx)
    stmt = select(RefundRequest).where(RefundRequest.id == refund_request_id)
    if ctx.is_customer_mode:
        stmt = stmt.where(RefundRequest.customer_id == ctx.customer_id)
    req = (await session.execute(stmt)).scalar_one_or_none()
    if req is None:
        raise MCPToolError("Refund request not found or not accessible")

    events: list[TimelineEvent] = [
        TimelineEvent(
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
            TimelineEvent(
                timestamp=dec.created_at,
                event_type="policy.evaluated",
                summary=f"Deterministic policy outcome: {dec.outcome}",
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
            TimelineEvent(
                timestamp=approval.decided_at,
                event_type=f"approval.{approval.decision}",
                summary=f"Human reviewer {approval.decision} request",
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
            TimelineEvent(
                timestamp=exe.submitted_at or exe.created_at,
                event_type=f"execution.{exe.status}",
                summary=f"Refund execution status: {exe.status}",
                details={
                    "amount_minor": exe.amount_minor,
                    "currency": exe.currency,
                    "reconciliation_status": exe.reconciliation_status,
                },
            )
        )

    _ = AuditLog  # referenced for schema consistency
    events.sort(key=lambda e: e.timestamp)
    return RefundTimelineOutput(
        refund_request_id=req.id,
        current_status=req.status,
        events=events,
    )
