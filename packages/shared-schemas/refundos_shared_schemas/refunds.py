"""Refund, return, policy, approval, and execution schemas for RefundOS Phase 3."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_currency(value: str) -> str:
    cleaned = value.strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError("currency must be a 3-letter ISO 4217 code")
    return cleaned


class ReturnItemRequest(BaseModel):
    """Order item and quantity to return."""

    model_config = ConfigDict(frozen=True)

    order_item_id: UUID
    quantity: int = Field(gt=0)


class ReturnCreateRequest(BaseModel):
    """Customer return request payload."""

    model_config = ConfigDict(frozen=True)

    order_id: UUID
    reason: str = Field(min_length=3, max_length=2000)
    items: list[ReturnItemRequest] = Field(min_length=1)
    evidence_urls: list[str] = Field(default_factory=list)


class ReturnItemResponse(BaseModel):
    """Return request item detail."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    order_item_id: UUID
    quantity: int


class ReturnResponse(BaseModel):
    """Customer return request response."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    order_id: UUID
    customer_id: UUID
    reason: str
    status: str
    evidence_urls: list[str]
    items: list[ReturnItemResponse]
    created_at: datetime
    updated_at: datetime


class RefundPolicyResponse(BaseModel):
    """Versioned tenant refund policy response."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    version: int
    is_active: bool
    auto_refund_threshold_minor: int
    return_window_days: int
    require_photo: bool = False
    require_video: bool = False
    require_evidence_above_minor: int | None
    refund_tax_proportionally: bool
    refund_shipping: bool
    allow_partial_refunds: bool
    max_prior_refund_ratio_pct: int
    restricted_product_ids: list[UUID]
    created_at: datetime


class RefundPolicyUpdateRequest(BaseModel):
    """Create a new active version of the tenant refund policy."""

    model_config = ConfigDict(frozen=True)

    auto_refund_threshold_minor: int = Field(default=500_000, ge=0)
    return_window_days: int = Field(default=30, ge=0, le=365)
    require_photo: bool = False
    require_video: bool = False
    require_evidence_above_minor: int | None = Field(default=None, ge=0)
    refund_tax_proportionally: bool = True
    refund_shipping: bool = False
    allow_partial_refunds: bool = True
    max_prior_refund_ratio_pct: int = Field(default=80, ge=1, le=100)
    restricted_product_ids: list[UUID] = Field(default_factory=list)


class RefundRequestCreateRequest(BaseModel):
    """Customer refund request submission payload."""

    model_config = ConfigDict(frozen=True)

    order_id: UUID
    return_request_id: UUID | None = None
    requested_amount_minor: int | None = Field(default=None, gt=0, le=2_147_483_647, strict=True)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    reason: str = Field(min_length=3, max_length=2000)
    evidence: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return _normalize_currency(value)


class RefundInformationSubmitRequest(BaseModel):
    """Additional evidence/information submitted for a needs_information refund request."""

    model_config = ConfigDict(frozen=True)

    evidence: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=2000)


class ApprovalDecisionRequest(BaseModel):
    """Human reviewer approval payload (reviewer cannot alter amount)."""

    model_config = ConfigDict(frozen=True)

    note: str | None = Field(default=None, max_length=2000)


class ApprovalRejectionRequest(BaseModel):
    """Human reviewer rejection payload requiring a mandatory non-empty reason."""

    model_config = ConfigDict(frozen=True)

    note: str = Field(min_length=3, max_length=2000)

    @field_validator("note")
    @classmethod
    def validate_non_blank_note(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Rejection reason must contain at least 3 non-whitespace characters")
        return cleaned


class RefundEligibilityResponse(BaseModel):
    """Read-only deterministic refund eligibility preview for a customer order."""

    model_config = ConfigDict(frozen=True)

    order_id: UUID
    outcome: str
    eligible: bool
    calculated_amount_minor: int
    remaining_refundable_minor: int
    currency: str
    requires_human_approval: bool
    risk_score: int
    risk_signals: list[str]
    reasons: list[str]
    rule_ids: list[str]
    policy_version: int


class RefundTimelineEventResponse(BaseModel):
    """Sanitized chronological timeline event (never exposes authorization secrets/IDs)."""

    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    event_type: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class RefundTimelineResponse(BaseModel):
    """Chronological lifecycle timeline for a refund request."""

    model_config = ConfigDict(frozen=True)

    refund_request_id: UUID
    current_status: str
    events: list[RefundTimelineEventResponse]


class ApprovalCustomerSummary(BaseModel):
    """Customer summary for reviewer case context."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    email: str


class ApprovalOrderItemSummary(BaseModel):
    """Order line item summary for reviewer case context."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    product_id: UUID
    product_name: str
    sku: str | None
    unit_price_minor: int
    quantity: int
    line_total_minor: int


class ApprovalOrderSummary(BaseModel):
    """Order summary for reviewer case context."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    order_number: str
    status: str
    subtotal_minor: int
    tax_minor: int
    shipping_minor: int
    total_minor: int
    currency: str
    created_at: datetime
    items: list[ApprovalOrderItemSummary]


class ApprovalPaymentSummary(BaseModel):
    """Sanitized payment summary for reviewer case context."""

    model_config = ConfigDict(frozen=True)

    provider: str
    provider_payment_id: str | None
    amount_minor: int
    currency: str
    status: str


class RefundDecisionResponse(BaseModel):
    """Deterministic policy decision summary."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    policy_id: UUID
    policy_version: int
    outcome: str
    eligible: bool
    calculated_amount_minor: int
    currency: str
    requires_human_approval: bool
    risk_score: int
    risk_signals: list[str]
    reasons: list[str]
    rule_ids: list[str]
    created_at: datetime


class RefundApprovalResponse(BaseModel):
    """Human reviewer approval/rejection record."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    reviewer_membership_id: UUID
    reviewer_user_id: UUID
    decision: str
    note: str | None
    decided_at: datetime


class RefundExecutionResponse(BaseModel):
    """Durable payment provider refund execution record."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    provider: str
    provider_refund_id: str | None
    amount_minor: int
    currency: str
    idempotency_key: str
    status: str
    reconciliation_status: str
    last_error_code: str | None
    last_error_detail: str | None
    submitted_at: datetime | None
    completed_at: datetime | None


class RefundRequestResponse(BaseModel):
    """Complete refund request view including decision, approval, and execution."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    order_id: UUID
    customer_id: UUID
    return_request_id: UUID | None
    policy_id: UUID
    policy_version: int
    requested_amount_minor: int | None
    approved_amount_minor: int | None
    currency: str
    reason: str
    evidence: dict[str, Any]
    status: str
    idempotency_key: str
    latest_decision: RefundDecisionResponse | None = None
    approval: RefundApprovalResponse | None = None
    latest_execution: RefundExecutionResponse | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalCaseDetailResponse(BaseModel):
    """Full reviewer case context for an approval ticket (no authorization IDs/tokens)."""

    model_config = ConfigDict(frozen=True)

    refund_request: RefundRequestResponse
    customer: ApprovalCustomerSummary
    order: ApprovalOrderSummary
    payment: ApprovalPaymentSummary | None
    prior_refund_count: int
    prior_refunded_amount_minor: int
