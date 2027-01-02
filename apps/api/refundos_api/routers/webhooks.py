"""Payment provider webhook endpoints with signature verification and idempotency."""

import json
import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Request, status
from refundos_database import (
    AuditLog,
    Order,
    OrderStatus,
    PaymentAttempt,
    PaymentAttemptStatus,
    RefundExecutionStatus,
    WebhookProcessingStatus,
    can_transition_order,
    set_tenant_rls_context,
)
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.dependencies import get_db_session, get_payment_adapter
from refundos_api.errors import AppError
from refundos_api.payments import PaymentProviderAdapter
from refundos_api.services.refund_sync import settle_refund

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks/payments", tags=["webhooks"])


@router.post(
    "/razorpay",
    summary="Receive and process Razorpay payment webhooks",
)
async def razorpay_webhook(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
    x_razorpay_signature: Annotated[str | None, Header()] = None,
    x_razorpay_event_id: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    """Verify Razorpay HMAC signature, persist event idempotently, and reconcile state."""
    raw_body = await request.body()
    if not x_razorpay_signature or not payment_adapter.verify_webhook_signature(
        raw_body=raw_body,
        signature=x_razorpay_signature,
    ):
        raise AppError(
            code="invalid_webhook_signature",
            message="Invalid webhook signature",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(
            code="invalid_webhook_payload",
            message="Malformed JSON webhook payload",
            status_code=status.HTTP_400_BAD_REQUEST,
        ) from exc

    try:
        event_type = payload["event"]
        if event_type in ("refund.processed", "refund.failed"):
            entity = payload["payload"]["refund"]["entity"]
            if not isinstance(entity, dict):
                return {"status": "ignored"}
            return await _refund_webhook(session, event_type, entity)
        entity = payload["payload"]["payment"]["entity"]
        provider_order_id = entity["order_id"]
        provider_payment_id = entity["id"]
        provider_status = entity["status"]
        if not all(
            isinstance(v, str) and v
            for v in (event_type, provider_order_id, provider_payment_id, provider_status)
        ):
            return {"status": "ignored"}
    except (KeyError, TypeError):
        return {"status": "ignored"}

    event_id = (
        (x_razorpay_event_id or "").strip()
        or str(payload.get("id") or "").strip()
        or f"{event_type}:{provider_payment_id}"
    )
    if event_type not in ("payment.captured", "payment.authorized", "payment.failed") or (
        event_type != f"payment.{provider_status}"
    ):
        return {"status": "ignored", "event_id": event_id}

    async with session.begin():
        target = (
            (
                await session.execute(
                    text(
                        "SELECT tenant_id, order_id, payment_attempt_id "
                        "FROM resolve_webhook_payment_target(:provider, :order_id, :payment_id)"
                    ),
                    {
                        "provider": "razorpay",
                        "order_id": provider_order_id,
                        "payment_id": provider_payment_id,
                    },
                )
            )
            .mappings()
            .first()
        )

        resolved_tenant_id = UUID(str(target["tenant_id"])) if target else None

        event_row = (
            (
                await session.execute(
                    text(
                        "SELECT id, processing_status, is_new "
                        "FROM record_or_get_webhook_event("
                        ":id, :provider, :event_id, :tenant_id, :event_type"
                        ")"
                    ),
                    {
                        "id": uuid4(),
                        "provider": "razorpay",
                        "event_id": event_id,
                        "tenant_id": resolved_tenant_id,
                        "event_type": event_type,
                    },
                )
            )
            .mappings()
            .one()
        )

        webhook_db_id = UUID(str(event_row["id"]))
        if not event_row["is_new"] and event_row["processing_status"] in (
            WebhookProcessingStatus.PROCESSED.value,
            WebhookProcessingStatus.IGNORED.value,
        ):
            return {"status": "already_processed", "event_id": event_id}

        if target is None or resolved_tenant_id is None:
            await session.execute(
                text("SELECT update_webhook_event_status(:id, :tenant_id, :status, :error_detail)"),
                {
                    "id": webhook_db_id,
                    "tenant_id": None,
                    "status": WebhookProcessingStatus.IGNORED.value,
                    "error_detail": "No matching payment_attempt found",
                },
            )
            return {"status": "ignored", "event_id": event_id}

        await set_tenant_rls_context(session, resolved_tenant_id)

        attempt = (
            await session.execute(
                select(PaymentAttempt)
                .where(PaymentAttempt.id == UUID(str(target["payment_attempt_id"])))
                .with_for_update()
            )
        ).scalar_one()
        order = (
            await session.execute(
                select(Order).where(Order.id == UUID(str(target["order_id"]))).with_for_update()
            )
        ).scalar_one()

        if provider_order_id != attempt.provider_order_id or (
            event_type == "payment.captured"
            and (
                entity.get("amount") != attempt.amount_minor
                or entity.get("currency") != attempt.currency
                or attempt.amount_minor != order.total_minor
                or attempt.currency != order.currency
                or entity.get("captured") is False
            )
        ):
            raise AppError(code="payment_mismatch", message="Payment mismatch", status_code=400)

        # A failed payment can be followed by a different payment on the same order.
        # Refunds must always reference the captured ID, regardless of delivery order.
        if attempt.status != PaymentAttemptStatus.CAPTURED.value:
            if event_type == "payment.captured":
                attempt.provider_payment_id = provider_payment_id
                attempt.status = PaymentAttemptStatus.CAPTURED.value
                attempt.failure_reason = None
                attempt.provider_captured_at = datetime.now(UTC)
                if can_transition_order(order.status, OrderStatus.PAID.value):
                    order.status = OrderStatus.PAID.value
            elif event_type == "payment.authorized":
                attempt.provider_payment_id = provider_payment_id
                attempt.status = PaymentAttemptStatus.AUTHORIZED.value
            elif attempt.provider_payment_id in (None, provider_payment_id):
                attempt.provider_payment_id = provider_payment_id
                attempt.status = PaymentAttemptStatus.FAILED.value
                attempt.failure_reason = entity.get("error_description")
                if can_transition_order(order.status, OrderStatus.PAYMENT_FAILED.value):
                    order.status = OrderStatus.PAYMENT_FAILED.value

        session.add(
            AuditLog(
                id=uuid4(),
                tenant_id=resolved_tenant_id,
                actor_user_id=None,
                action="payment.webhook_processed",
                resource_type="order",
                resource_id=str(order.id),
                details={
                    "event_id": event_id,
                    "event_type": event_type,
                    "order_status": order.status,
                    "payment_status": attempt.status,
                },
            )
        )

        await session.execute(
            text("SELECT update_webhook_event_status(:id, :tenant_id, :status, :error_detail)"),
            {
                "id": webhook_db_id,
                "tenant_id": resolved_tenant_id,
                "status": WebhookProcessingStatus.PROCESSED.value,
                "error_detail": None,
            },
        )

    return {"status": "processed", "event_id": event_id}


async def _refund_webhook(
    session: AsyncSession, event: str, entity: dict[str, object]
) -> dict[str, str]:
    """Only verified events for an exact existing execution can move it to a terminal state."""
    payment_id, refund_id = entity.get("payment_id"), entity.get("id")
    amount, currency = entity.get("amount"), entity.get("currency")
    if (
        not isinstance(payment_id, str)
        or not payment_id
        or not isinstance(refund_id, str)
        or not refund_id
        or type(amount) is not int
        or not isinstance(currency, str)
        or event != f"refund.{entity.get('status')}"
    ):
        return {"status": "ignored"}
    async with session.begin():
        tenant_id = await session.scalar(
            text(
                "SELECT tenant_id FROM "
                "resolve_webhook_payment_target('razorpay', NULL, :payment_id)"
            ),
            {"payment_id": payment_id},
        )
        if tenant_id is None:
            return {"status": "ignored"}
        await set_tenant_rls_context(session, tenant_id)
        updated = await settle_refund(
            session,
            tenant_id=tenant_id,
            payment_id=payment_id,
            refund_id=refund_id,
            amount=amount,
            currency=currency,
            outcome=RefundExecutionStatus.SUCCEEDED
            if event == "refund.processed"
            else RefundExecutionStatus.FAILED,
            source="signed_webhook",
        )
        return {"status": "processed" if updated else "ignored"}
