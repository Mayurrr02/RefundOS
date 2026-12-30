"""Phase 3 refund domain SQLAlchemy models and explicit state machine."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from refundos_database.base import Base, TenantScopedMixin, TimestampMixin, tenant_scoped_fk
from refundos_database.models.enums import (
    ReconciliationStatus,
    RefundAuthorizationStatus,
    RefundRequestStatus,
    ReturnRequestStatus,
)

REFUND_REQUEST_TRANSITIONS: dict[RefundRequestStatus, frozenset[RefundRequestStatus]] = {
    RefundRequestStatus.SUBMITTED: frozenset(
        {
            RefundRequestStatus.NEEDS_INFORMATION,
            RefundRequestStatus.AWAITING_HUMAN_APPROVAL,
            RefundRequestStatus.RISK_REVIEW,
            RefundRequestStatus.APPROVED,
            RefundRequestStatus.REJECTED,
            RefundRequestStatus.CANCELLED,
        }
    ),
    RefundRequestStatus.NEEDS_INFORMATION: frozenset(
        {
            RefundRequestStatus.NEEDS_INFORMATION,
            RefundRequestStatus.AWAITING_HUMAN_APPROVAL,
            RefundRequestStatus.RISK_REVIEW,
            RefundRequestStatus.APPROVED,
            RefundRequestStatus.REJECTED,
            RefundRequestStatus.CANCELLED,
        }
    ),
    RefundRequestStatus.AWAITING_HUMAN_APPROVAL: frozenset(
        {
            RefundRequestStatus.APPROVED,
            RefundRequestStatus.REJECTED,
            RefundRequestStatus.CANCELLED,
        }
    ),
    RefundRequestStatus.RISK_REVIEW: frozenset(
        {
            RefundRequestStatus.APPROVED,
            RefundRequestStatus.REJECTED,
            RefundRequestStatus.CANCELLED,
        }
    ),
    RefundRequestStatus.APPROVED: frozenset(
        {
            RefundRequestStatus.PROCESSING,
            RefundRequestStatus.SUCCEEDED,
            RefundRequestStatus.FAILED,
            RefundRequestStatus.RECONCILIATION_REQUIRED,
        }
    ),
    RefundRequestStatus.PROCESSING: frozenset(
        {
            RefundRequestStatus.SUCCEEDED,
            RefundRequestStatus.FAILED,
            RefundRequestStatus.RECONCILIATION_REQUIRED,
        }
    ),
    RefundRequestStatus.RECONCILIATION_REQUIRED: frozenset(
        {
            RefundRequestStatus.PROCESSING,
            RefundRequestStatus.SUCCEEDED,
            RefundRequestStatus.FAILED,
        }
    ),
    RefundRequestStatus.SUCCEEDED: frozenset(),
    RefundRequestStatus.REJECTED: frozenset(),
    RefundRequestStatus.CANCELLED: frozenset(),
    RefundRequestStatus.FAILED: frozenset(),
}


def can_transition_refund_request(current: str, target: str) -> bool:
    """Return True if a refund request can transition from current to target status."""
    try:
        curr_enum = RefundRequestStatus(current)
        targ_enum = RefundRequestStatus(target)
    except ValueError:
        return False
    return targ_enum in REFUND_REQUEST_TRANSITIONS[curr_enum]


class RefundPolicy(Base, TenantScopedMixin, TimestampMixin):
    """Versioned tenant refund policy (default INR 5,000 = 500000 paise threshold)."""

    __tablename__ = "refund_policies"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        UniqueConstraint("tenant_id", "id", name="uq_refund_policies_tenant_id_id"),
        UniqueConstraint("tenant_id", "version", name="uq_refund_policies_tenant_id_version"),
        Index(
            "ix_refund_policies_single_active",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_active = true"),
        ),
        CheckConstraint("version >= 1", name="positive_version"),
        CheckConstraint("auto_refund_threshold_minor >= 0", name="non_negative_threshold"),
        CheckConstraint("return_window_days >= 0", name="non_negative_window"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    auto_refund_threshold_minor: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=500_000,
        server_default=text("500000"),
    )
    return_window_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=30,
        server_default=text("30"),
    )
    require_photo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    require_video: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    require_evidence_above_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    refund_tax_proportionally: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    refund_shipping: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    allow_partial_refunds: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    max_prior_refund_ratio_pct: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=80,
        server_default=text("80"),
    )
    restricted_product_ids: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class ReturnRequest(Base, TenantScopedMixin, TimestampMixin):
    """Customer return request against an order."""

    __tablename__ = "return_requests"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("order_id", "orders", ondelete="RESTRICT"),
        tenant_scoped_fk("customer_id", "customers", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_return_requests_tenant_id_id"),
        CheckConstraint(
            "status IN ('requested', 'approved', 'rejected', 'cancelled')",
            name="valid_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    customer_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ReturnRequestStatus.REQUESTED.value,
        server_default=ReturnRequestStatus.REQUESTED.value,
    )
    evidence_urls: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )


class ReturnRequestItem(Base, TenantScopedMixin, TimestampMixin):
    """Line item and quantity requested in a return request."""

    __tablename__ = "return_request_items"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("return_request_id", "return_requests", ondelete="CASCADE"),
        tenant_scoped_fk("order_item_id", "order_items", ondelete="RESTRICT"),
        UniqueConstraint(
            "tenant_id",
            "return_request_id",
            "order_item_id",
            name="uq_return_request_items_tenant_ret_item",
        ),
        CheckConstraint("quantity > 0", name="positive_quantity"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    return_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    order_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)


class RefundRequest(Base, TenantScopedMixin, TimestampMixin):
    """Customer refund request evaluated against a versioned tenant policy."""

    __tablename__ = "refund_requests"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("order_id", "orders", ondelete="RESTRICT"),
        tenant_scoped_fk("customer_id", "customers", ondelete="RESTRICT"),
        tenant_scoped_fk("return_request_id", "return_requests", ondelete="SET NULL"),
        tenant_scoped_fk("policy_id", "refund_policies", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_refund_requests_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_refund_requests_tenant_id_idempotency_key",
        ),
        CheckConstraint(
            "status IN ("
            "'submitted', 'needs_information', 'awaiting_human_approval', "
            "'risk_review', 'approved', 'rejected', 'cancelled', "
            "'processing', 'succeeded', 'failed', 'reconciliation_required'"
            ")",
            name="valid_status",
        ),
        CheckConstraint("char_length(currency) = 3", name="valid_currency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    customer_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    return_request_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    policy_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="INR",
        server_default="INR",
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=RefundRequestStatus.SUBMITTED.value,
        server_default=RefundRequestStatus.SUBMITTED.value,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)


class RefundDecisionRecord(Base, TenantScopedMixin, TimestampMixin):
    """Durable record of a deterministic policy evaluation."""

    __tablename__ = "refund_decision_records"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("refund_request_id", "refund_requests", ondelete="CASCADE"),
        tenant_scoped_fk("policy_id", "refund_policies", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_refund_decision_records_tenant_id_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    refund_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    policy_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    eligible: Mapped[bool] = mapped_column(Boolean, nullable=False)
    calculated_amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    requires_human_approval: Mapped[bool] = mapped_column(Boolean, nullable=False)
    risk_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    risk_signals: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    reasons: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    rule_ids: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    evaluation_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )


class RefundApproval(Base, TenantScopedMixin, TimestampMixin):
    """Durable human reviewer approval or rejection for a refund request."""

    __tablename__ = "refund_approvals"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("refund_request_id", "refund_requests", ondelete="CASCADE"),
        tenant_scoped_fk("reviewer_membership_id", "tenant_memberships", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_refund_approvals_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "refund_request_id",
            name="uq_refund_approvals_tenant_request",
        ),
        CheckConstraint("decision IN ('approved', 'rejected')", name="valid_decision"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    refund_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    reviewer_membership_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    reviewer_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RefundAuthorization(Base, TenantScopedMixin, TimestampMixin):
    """Durable one-time authorization record required before executing any refund."""

    __tablename__ = "refund_authorizations"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("refund_request_id", "refund_requests", ondelete="CASCADE"),
        tenant_scoped_fk("payment_attempt_id", "payment_attempts", ondelete="RESTRICT"),
        tenant_scoped_fk("approval_id", "refund_approvals", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_refund_authorizations_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "refund_request_id",
            name="uq_refund_authorizations_tenant_request",
        ),
        CheckConstraint(
            "status IN ('active', 'consumed', 'expired', 'revoked')",
            name="valid_status",
        ),
        CheckConstraint("authorized_amount_minor > 0", name="positive_amount"),
        CheckConstraint("char_length(currency) = 3", name="valid_currency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    refund_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    payment_attempt_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    authorized_amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    approval_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=RefundAuthorizationStatus.ACTIVE.value,
        server_default=RefundAuthorizationStatus.ACTIVE.value,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RefundExecution(Base, TenantScopedMixin, TimestampMixin):
    """Durable payment-provider refund execution record supporting reconciliation."""

    __tablename__ = "refund_executions"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("refund_request_id", "refund_requests", ondelete="RESTRICT"),
        tenant_scoped_fk("authorization_id", "refund_authorizations", ondelete="RESTRICT"),
        tenant_scoped_fk("payment_attempt_id", "payment_attempts", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_refund_executions_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_refund_executions_tenant_id_idempotency_key",
        ),
        CheckConstraint(
            "status IN ('submitted', 'processing', 'succeeded', "
            "'failed', 'reconciliation_required')",
            name="valid_status",
        ),
        CheckConstraint(
            "reconciliation_status IN ('not_needed', 'pending', 'reconciled', 'discrepancy')",
            name="valid_reconciliation_status",
        ),
        CheckConstraint("amount_minor > 0", name="positive_amount"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    refund_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    authorization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    payment_attempt_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_refund_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reconciliation_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ReconciliationStatus.NOT_NEEDED.value,
        server_default=ReconciliationStatus.NOT_NEEDED.value,
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EvidenceFile(Base, TenantScopedMixin):
    """File bytes kept separate from request JSON and ordinary API responses."""

    __tablename__ = "refund_evidence_files"
    __table_args__ = (
        tenant_scoped_fk("request_id", "refund_requests", ondelete="CASCADE"),
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "request_id", "digest", name="uq_evidence_request_digest"),
    )
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    request_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True))
    digest: Mapped[str] = mapped_column(String(64))
    content_type: Mapped[str] = mapped_column(String(40))
    data: Mapped[bytes] = mapped_column(LargeBinary)
