"""Strict Pydantic input and output schemas for RefundOS MCP tools.

All input schemas use `extra="forbid"` so arbitrary model-supplied arguments
such as `tenant_id`, `customer_id`, or `authorized` are rejected.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_currency(value: str) -> str:
    cleaned = value.strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError("currency must be a 3-letter ISO 4217 code")
    return cleaned


# ---------------------------------------------------------------------------
# Strict Input Schemas (extra="forbid")
# ---------------------------------------------------------------------------


class ListOrdersInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    limit: int = Field(default=20, ge=1, le=100)


class OrderIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: UUID


class CheckRefundEligibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: UUID
    return_request_id: UUID | None = None
    requested_amount_minor: int | None = Field(default=None, gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return _normalize_currency(value)


class CreateRefundRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: UUID
    return_request_id: UUID | None = None
    requested_amount_minor: int | None = Field(default=None, gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    reason: str = Field(min_length=3, max_length=2000)
    evidence: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return _normalize_currency(value)


class RefundRequestIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    refund_request_id: UUID


class ReturnItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_item_id: UUID
    quantity: int = Field(gt=0)


class CreateReturnRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: UUID
    reason: str = Field(min_length=3, max_length=2000)
    items: list[ReturnItemInput] = Field(min_length=1)
    evidence_urls: list[str] = Field(default_factory=list)


class ReturnRequestIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    return_request_id: UUID


class SubmitRefundInfoInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    refund_request_id: UUID
    evidence: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=2000)


class EmptyInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------------------------------------------------------
# Output Schemas (never expose secrets or RefundAuthorization IDs/tokens)
# ---------------------------------------------------------------------------


class EligibilityOutput(BaseModel):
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


class ReviewerAvailabilityItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    membership_id: UUID
    user_id: UUID
    role: str
    status: str


class ReviewerAvailabilityOutput(BaseModel):
    model_config = ConfigDict(frozen=True)

    active_reviewers: list[ReviewerAvailabilityItem]
    pending_approval_count: int


class TimelineEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    event_type: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class RefundTimelineOutput(BaseModel):
    model_config = ConfigDict(frozen=True)

    refund_request_id: UUID
    current_status: str
    events: list[TimelineEvent]
