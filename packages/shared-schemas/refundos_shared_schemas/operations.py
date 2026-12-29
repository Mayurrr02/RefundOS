"""Schemas for Phase 7 notifications, admin analytics, refund operations, and observability."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class InAppNotificationResponse(BaseModel):
    """In-app notification item."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    user_id: UUID
    event_type: str
    title: str
    body: str
    resource_type: str | None
    resource_id: str | None
    is_read: bool
    read_at: datetime | None
    created_at: datetime


class NotificationPreferenceResponse(BaseModel):
    """Per-user, per-tenant notification channel preferences."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    user_id: UUID
    in_app_enabled: bool
    email_enabled: bool


class NotificationPreferenceUpdateRequest(BaseModel):
    """Update notification channel preferences."""

    model_config = ConfigDict(frozen=True)

    in_app_enabled: bool
    email_enabled: bool


class OutboxDispatchResponse(BaseModel):
    """Summary of an outbox delivery batch."""

    model_config = ConfigDict(frozen=True)

    processed: int
    delivered: int
    failed: int
    dead_lettered: int


class CurrencyAnalytics(BaseModel):
    """Refund financial totals strictly scoped to a single ISO currency."""

    model_config = ConfigDict(frozen=True)

    currency: str
    total_requested_minor: int
    total_approved_minor: int
    total_succeeded_minor: int
    total_pending_minor: int
    request_count: int


class DailyTrendPoint(BaseModel):
    """Daily refund request count and per-currency succeeded volume."""

    model_config = ConfigDict(frozen=True)

    date: str
    request_count: int
    succeeded_by_currency_minor: dict[str, int]


class RecentActivityItem(BaseModel):
    """Sanitized recent audit activity entry."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    action: str
    resource_type: str
    resource_id: str | None
    created_at: datetime


class OperationsAnalyticsResponse(BaseModel):
    """Tenant operations analytics with strictly separated currency metrics."""

    model_config = ConfigDict(frozen=True)

    total_refund_requests: int
    pending_approvals_count: int
    reconciliation_backlog_count: int
    risk_review_count: int
    status_distribution: dict[str, int]
    currency_metrics: dict[str, CurrencyAnalytics]
    daily_trends: list[DailyTrendPoint]
    recent_activity: list[RecentActivityItem]


class OperationsExecutionItem(BaseModel):
    """Redacted execution history item for Refund Operations Center."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    provider: str
    provider_refund_id: str | None
    amount_minor: int
    currency: str
    status: str
    reconciliation_status: str
    last_error_code: str | None
    last_error_detail: str | None
    submitted_at: datetime | None
    completed_at: datetime | None


class OperationsRefundItem(BaseModel):
    """Refund request row for Admin Refund Operations Center."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    order_id: UUID
    status: str
    requested_amount_minor: int | None
    approved_amount_minor: int | None
    currency: str
    policy_version: int
    reason: str
    executions: list[OperationsExecutionItem]
    created_at: datetime
    updated_at: datetime


class OperationsRefundListResponse(BaseModel):
    """Paginated refund operations list."""

    model_config = ConfigDict(frozen=True)

    items: list[OperationsRefundItem]
    total: int
    limit: int
    offset: int


class ReconcileResultResponse(BaseModel):
    """Summary of safe reconciliation run."""

    model_config = ConfigDict(frozen=True)

    reconciled_count: int
    execution_ids: list[UUID]


class OperationalAlert(BaseModel):
    """Operational alert triggered by threshold checks."""

    model_config = ConfigDict(frozen=True)

    code: str
    severity: str
    message: str
    current_value: int | float


class ObservabilityResponse(BaseModel):
    """JSON metrics snapshot and evaluated operational alerts."""

    model_config = ConfigDict(frozen=True)

    counters: dict[str, int]
    latency_avg_ms: dict[str, float]
    backlog: dict[str, int] = Field(default_factory=dict)
    alerts: list[OperationalAlert]
    extra: dict[str, Any] = Field(default_factory=dict)
