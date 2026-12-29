"""PaymentAttempt and WebhookEvent SQLAlchemy models."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from refundos_database.base import Base, TenantScopedMixin, TimestampMixin, tenant_scoped_fk
from refundos_database.models.enums import PaymentAttemptStatus, WebhookProcessingStatus


class PaymentAttempt(Base, TenantScopedMixin, TimestampMixin):
    """Tenant-scoped payment attempt linked to an order."""

    __tablename__ = "payment_attempts"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("order_id", "orders", ondelete="CASCADE"),
        UniqueConstraint("tenant_id", "id", name="uq_payment_attempts_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_payment_attempts_tenant_id_idempotency_key",
        ),
        CheckConstraint(
            "status IN ('pending', 'authorized', 'captured', 'failed', 'cancelled')",
            name="valid_status",
        ),
        CheckConstraint("amount_minor >= 0", name="non_negative_amount"),
        CheckConstraint("char_length(currency) = 3", name="valid_currency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_order_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )
    provider_payment_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="INR",
        server_default="INR",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=PaymentAttemptStatus.PENDING.value,
        server_default=PaymentAttemptStatus.PENDING.value,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    provider_captured_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class WebhookEvent(Base):
    """Idempotency and processing ledger for incoming payment provider webhooks."""

    __tablename__ = "webhook_events"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "provider_event_id",
            name="uq_webhook_events_provider_event_id",
        ),
        CheckConstraint(
            "processing_status IN ('received', 'processed', 'ignored', 'failed')",
            name="valid_processing_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tenant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=WebhookProcessingStatus.RECEIVED.value,
        server_default=WebhookProcessingStatus.RECEIVED.value,
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
