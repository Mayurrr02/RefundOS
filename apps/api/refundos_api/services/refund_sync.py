"""Settle existing Razorpay executions without ever initiating a refund."""

from datetime import UTC, datetime
from uuid import UUID

from refundos_database import (
    AuditLog,
    PaymentAttempt,
    ReconciliationStatus,
    RefundExecution,
    RefundExecutionStatus,
    RefundRequest,
    RefundRequestStatus,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def settle_refund(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    payment_id: str,
    refund_id: str,
    amount: int,
    currency: str,
    outcome: RefundExecutionStatus,
    source: str,
) -> bool:
    """Lock in the same order as admin reconciliation. Never overwrite terminal results."""
    if outcome not in (RefundExecutionStatus.SUCCEEDED, RefundExecutionStatus.FAILED):
        return False
    execution = (
        await session.execute(
            select(RefundExecution)
            .join(PaymentAttempt, PaymentAttempt.id == RefundExecution.payment_attempt_id)
            .where(
                RefundExecution.tenant_id == tenant_id,
                PaymentAttempt.tenant_id == tenant_id,
                PaymentAttempt.provider == "razorpay",
                PaymentAttempt.provider_payment_id == payment_id,
                RefundExecution.provider == "razorpay",
                RefundExecution.provider_refund_id == refund_id,
                RefundExecution.amount_minor == amount,
                RefundExecution.currency == currency,
                RefundExecution.reconciliation_status == ReconciliationStatus.PENDING.value,
                RefundExecution.status.in_(("submitted", "processing", "reconciliation_required")),
            )
            .with_for_update(of=RefundExecution)
        )
    ).scalar_one_or_none()
    if execution is None:
        return False
    req = await session.scalar(
        select(RefundRequest)
        .where(
            RefundRequest.id == execution.refund_request_id,
            RefundRequest.tenant_id == tenant_id,
            RefundRequest.status.in_(("processing", "reconciliation_required")),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if req is None:
        return False
    execution.status = outcome.value
    execution.reconciliation_status = ReconciliationStatus.RECONCILED.value
    execution.completed_at = datetime.now(UTC)
    failed = outcome == RefundExecutionStatus.FAILED
    execution.last_error_code = "refund_failed" if failed else None
    execution.last_error_detail = (
        "Check the failed refund with the payment provider." if failed else None
    )
    req.status = RefundRequestStatus.FAILED.value if failed else RefundRequestStatus.SUCCEEDED.value
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=None,
            action="refund.reconciled",
            resource_type="refund_request",
            resource_id=str(req.id),
            details={"source": source, "status": req.status},
        )
    )
    await session.flush()
    return True
