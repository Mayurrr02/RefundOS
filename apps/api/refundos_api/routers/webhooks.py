"""Payment provider webhook endpoints with signature verification and idempotency."""

import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Request, status
from refundos_database import (
    AuditLog,
    Order,
    OrderStatus,
    PaymentAttempt,
    PaymentAttemptStatus,
    WebhookProcessingStatus,
    can_transition_order,
    set_tenant_rls_context,
)
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.dependencies import get_db_session, get_payment_adapter
from refundos_api.errors import AppError
from refundos_api.payments import PaymentProviderAdapter, normalize_razorpay_status

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks/payments", tags=["webhooks"])


def _extract_razorpay_fields(
    payload: dict[str, Any],
    header_event_id: str | None,
) -> tuple[str, str, str | None, str | None, str | None, str | None]:
    """Extract (event_id, event_type, order_id, payment_id, status, error_description)."""
    event_type = str(payload.get("event", "unknown"))
    payment_entity = (
        payload.get("payload", {}).get("payment", {}).get("entity", {})
        if isinstance(payload.get("payload"), dict)
        else {}
    )
    order_entity = (
        payload.get("payload", {}).get("order", {}).get("entity", {})
        if isinstance(payload.get("payload"), dict)
        else {}
    )

    provider_payment_id = payment_entity.get("id")
    provider_order_id = payment_entity.get("order_id") or order_entity.get("id")
    provider_status = payment_entity.get("status") or order_entity.get("status")
    error_description = payment_entity.get("error_description")

    event_id = (
        (header_event_id or "").strip()
        or str(payload.get("id") or "").strip()
        or f"{event_type}:{provider_payment_id or provider_order_id or 'unknown'}"
    )
    return (
        event_id,
        event_type,
        str(provider_order_id) if provider_order_id else None,
        str(provider_payment_id) if provider_payment_id else None,
        str(provider_status) if provider_status else None,
        str(error_description) if error_description else None,
    )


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

    (
        event_id,
        event_type,
        provider_order_id,
        provider_payment_id,
        provider_status,
        error_description,
    ) = _extract_razorpay_fields(payload, x_razorpay_event_id)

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

        if provider_payment_id and attempt.provider_payment_id is None:
            attempt.provider_payment_id = provider_payment_id

        normalized_status = normalize_razorpay_status(provider_status or event_type)
        if event_type == "payment.captured" or normalized_status == PaymentAttemptStatus.CAPTURED:
            attempt.status = PaymentAttemptStatus.CAPTURED.value
            attempt.provider_captured_at = attempt.provider_captured_at or datetime.now(UTC)
            if can_transition_order(order.status, OrderStatus.PAID.value):
                order.status = OrderStatus.PAID.value
        elif (
            event_type == "payment.authorized"
            or normalized_status == PaymentAttemptStatus.AUTHORIZED
        ):
            if attempt.status != PaymentAttemptStatus.CAPTURED.value:
                attempt.status = PaymentAttemptStatus.AUTHORIZED.value
        elif event_type == "payment.failed" or normalized_status == PaymentAttemptStatus.FAILED:
            if attempt.status != PaymentAttemptStatus.CAPTURED.value:
                attempt.status = PaymentAttemptStatus.FAILED.value
                attempt.failure_reason = error_description or attempt.failure_reason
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
