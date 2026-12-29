"""Transactional notification outbox, safe template rendering, and delivery worker."""

import asyncio
import html
import logging
import smtplib
import ssl
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any, Protocol
from uuid import UUID, uuid4

from refundos_database import (
    InAppNotification,
    NotificationChannel,
    NotificationEventType,
    NotificationOutbox,
    NotificationOutboxStatus,
    NotificationPreference,
    User,
)
from refundos_shared_schemas import OutboxDispatchResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.config import Settings
from refundos_api.metrics import metrics_registry

logger = logging.getLogger(__name__)

_REDACTED_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "secret",
        "token",
        "access_token",
        "authorization_id",
        "key_secret",
        "webhook_secret",
        "phone",
    }
)


def redact_notification_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Strip sensitive keys and escape string values for safe storage/rendering."""
    cleaned: dict[str, Any] = {}
    for k, v in payload.items():
        if k.lower() in _REDACTED_KEYS:
            continue
        if isinstance(v, str):
            cleaned[k] = html.escape(v, quote=True)
        elif isinstance(v, dict):
            cleaned[k] = redact_notification_payload(v)
        else:
            cleaned[k] = v
    return cleaned


_TEMPLATES: dict[str, tuple[str, str]] = {
    NotificationEventType.REFUND_REQUEST_RECEIVED.value: (
        "Refund request received",
        "Your refund request {refund_request_id} has been received (status: {status}).",
    ),
    NotificationEventType.ADDITIONAL_INFO_REQUESTED.value: (
        "Additional information requested",
        "Please submit supporting evidence for refund request {refund_request_id}.",
    ),
    NotificationEventType.REFUND_APPROVED.value: (
        "Refund request approved",
        "Your refund request {refund_request_id} has been approved for execution.",
    ),
    NotificationEventType.REFUND_REJECTED.value: (
        "Refund request rejected",
        "Your refund request {refund_request_id} was rejected.",
    ),
    NotificationEventType.REFUND_EXECUTED.value: (
        "Refund executed",
        "Your refund for request {refund_request_id} ({currency} {amount_minor}) succeeded.",
    ),
    NotificationEventType.RECONCILIATION_PENDING.value: (
        "Refund reconciliation pending",
        "Refund request {refund_request_id} is awaiting provider reconciliation.",
    ),
    NotificationEventType.REVIEWER_APPROVAL_REQUESTED.value: (
        "Reviewer approval requested",
        "Refund request {refund_request_id} requires human reviewer attention.",
    ),
}


def render_notification_template(
    event_type: str,
    safe_payload: dict[str, Any],
) -> tuple[str, str]:
    """Render HTML-escaped subject and body for a notification event."""
    subject_tpl, body_tpl = _TEMPLATES.get(
        event_type,
        ("Refund update", "Update for refund request {refund_request_id}."),
    )
    fmt_args: dict[str, Any] = {
        "refund_request_id": html.escape(str(safe_payload.get("refund_request_id", ""))),
        "status": html.escape(str(safe_payload.get("status", ""))),
        "currency": html.escape(str(safe_payload.get("currency", ""))),
        "amount_minor": html.escape(str(safe_payload.get("amount_minor", ""))),
    }
    return subject_tpl.format(**fmt_args), body_tpl.format(**fmt_args)


class EmailTransport(Protocol):
    """Protocol for email delivery adapters."""

    async def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        body: str,
    ) -> None:
        """Deliver an email notification."""
        ...


class LoggingEmailTransport:
    """Development/test email transport that logs delivery without exposing secrets."""

    async def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        body: str,
    ) -> None:
        _ = body
        logger.info(
            "Simulated email notification delivered",
            extra={"extra_fields": {"subject": subject}},
        )


class SMTPEmailTransport:
    """Send plain-text notifications over authenticated implicit TLS."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send_email(self, *, to_email: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.settings.smtp_from
        message["To"] = to_email
        message["Subject"] = subject
        message.set_content(body)
        await asyncio.to_thread(self._deliver, message)

    def _deliver(self, message: EmailMessage) -> None:
        config = self.settings
        if not config.smtp_host or not config.smtp_password:
            raise RuntimeError("SMTP is not configured")
        try:
            with smtplib.SMTP_SSL(
                config.smtp_host, config.smtp_port, timeout=10, context=ssl.create_default_context()
            ) as client:
                client.login(config.smtp_username, config.smtp_password.get_secret_value())
                client.send_message(message)
        except OSError as exc:
            # SMTP responses may contain addresses or authentication details.
            raise RuntimeError("SMTP delivery failed") from exc


def get_email_transport(settings: Settings) -> EmailTransport:
    if settings.environment == "test" or (
        settings.environment == "development" and not settings.smtp_host
    ):
        return LoggingEmailTransport()
    return SMTPEmailTransport(settings)


async def enqueue_notification(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    recipient_user_id: UUID,
    event_type: NotificationEventType | str,
    idempotency_key: str,
    payload: dict[str, Any],
) -> list[NotificationOutbox]:
    """Persist outbox entries inside the caller's active database transaction."""
    event_val = event_type.value if isinstance(event_type, NotificationEventType) else event_type
    safe_payload = redact_notification_payload(payload)
    subject, body = render_notification_template(event_val, safe_payload)

    pref = (
        await session.execute(
            select(NotificationPreference).where(
                NotificationPreference.tenant_id == tenant_id,
                NotificationPreference.user_id == recipient_user_id,
            )
        )
    ).scalar_one_or_none()
    in_app_on = pref.in_app_enabled if pref else True
    email_on = pref.email_enabled if pref else True

    channels: list[str] = []
    if in_app_on:
        channels.append(NotificationChannel.IN_APP.value)
    if email_on:
        channels.append(NotificationChannel.EMAIL.value)

    created: list[NotificationOutbox] = []
    for ch in channels:
        ch_key = f"{idempotency_key}:{ch}"
        existing = (
            await session.execute(
                select(NotificationOutbox).where(
                    NotificationOutbox.tenant_id == tenant_id,
                    NotificationOutbox.idempotency_key == ch_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue

        entry = NotificationOutbox(
            id=uuid4(),
            tenant_id=tenant_id,
            recipient_user_id=recipient_user_id,
            event_type=event_val,
            channel=ch,
            idempotency_key=ch_key,
            payload=safe_payload,
            rendered_subject=subject,
            rendered_body=body,
            status=NotificationOutboxStatus.PENDING.value,
        )
        session.add(entry)
        created.append(entry)

    await session.flush()
    return created


async def process_notification_outbox(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    email_transport: EmailTransport,
    batch_size: int = 50,
) -> OutboxDispatchResponse:
    """Deliver due outbox notifications with bounded retries and dead-letter handling."""
    now = datetime.now(UTC)

    due_entries = (
        (
            await session.execute(
                select(NotificationOutbox)
                .where(
                    NotificationOutbox.tenant_id == tenant_id,
                    NotificationOutbox.status.in_(
                        (
                            NotificationOutboxStatus.PENDING.value,
                            NotificationOutboxStatus.FAILED.value,
                        )
                    ),
                    NotificationOutbox.next_attempt_at <= now,
                )
                .order_by(NotificationOutbox.created_at.asc())
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )

    email_ids = {e.recipient_user_id for e in due_entries if e.channel == NotificationChannel.EMAIL}
    recipients = {}
    if email_ids:
        users = await session.execute(select(User.id, User.email).where(User.id.in_(email_ids)))
        recipients = {row.id: row.email for row in users}

    delivered = 0
    failed = 0
    dead_lettered = 0

    for entry in due_entries:
        entry.attempts += 1
        try:
            if entry.channel == NotificationChannel.IN_APP.value:
                res_id = entry.payload.get("refund_request_id")
                session.add(
                    InAppNotification(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        user_id=entry.recipient_user_id,
                        event_type=entry.event_type,
                        title=entry.rendered_subject,
                        body=entry.rendered_body,
                        resource_type="refund_request" if res_id else None,
                        resource_id=str(res_id) if res_id else None,
                    )
                )
            elif entry.channel == NotificationChannel.EMAIL.value:
                email = recipients.get(entry.recipient_user_id)
                if not email:
                    raise RuntimeError("Recipient user not found")
                await email_transport.send_email(
                    to_email=email,
                    subject=entry.rendered_subject,
                    body=entry.rendered_body,
                )

            entry.status = NotificationOutboxStatus.DELIVERED.value
            entry.delivered_at = datetime.now(UTC)
            entry.last_error = None
            delivered += 1
            metrics_registry.inc("notifications_delivered_total")
        except Exception as exc:
            entry.last_error = str(exc)[:500]
            if entry.attempts >= entry.max_attempts:
                entry.status = NotificationOutboxStatus.DEAD_LETTER.value
                dead_lettered += 1
                metrics_registry.inc("notifications_dead_letter_total")
            else:
                entry.status = NotificationOutboxStatus.FAILED.value
                backoff_seconds = min(300, 2**entry.attempts)
                entry.next_attempt_at = datetime.now(UTC) + timedelta(seconds=backoff_seconds)
                failed += 1
                metrics_registry.inc("notifications_failed_total")

    await session.flush()
    return OutboxDispatchResponse(
        processed=len(due_entries),
        delivered=delivered,
        failed=failed,
        dead_lettered=dead_lettered,
    )
