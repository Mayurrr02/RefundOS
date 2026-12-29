"""Database domain enums for multi-tenancy and identity."""

from enum import StrEnum


class TenantStatus(StrEnum):
    """Lifecycle status of a tenant business."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    DISABLED = "disabled"


class MembershipRole(StrEnum):
    """Tenant-scoped RBAC roles."""

    OWNER = "owner"
    ADMIN = "admin"
    REFUND_REVIEWER = "refund_reviewer"
    CUSTOMER = "customer"


class MembershipStatus(StrEnum):
    """Lifecycle status of a user's membership in a tenant."""

    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"


class CartStatus(StrEnum):
    """Lifecycle status of a shopping cart."""

    ACTIVE = "active"
    CONVERTED = "converted"
    ABANDONED = "abandoned"


class OrderStatus(StrEnum):
    """Lifecycle status of a customer order."""

    PENDING_PAYMENT = "pending_payment"
    PAID = "paid"
    PAYMENT_FAILED = "payment_failed"
    CANCELLED = "cancelled"
    FULFILLED = "fulfilled"


class PaymentAttemptStatus(StrEnum):
    """Normalized payment attempt status."""

    PENDING = "pending"
    AUTHORIZED = "authorized"
    CAPTURED = "captured"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WebhookProcessingStatus(StrEnum):
    """Idempotent webhook event processing status."""

    RECEIVED = "received"
    PROCESSED = "processed"
    IGNORED = "ignored"
    FAILED = "failed"


class ReturnRequestStatus(StrEnum):
    """Lifecycle status of a customer return request."""

    REQUESTED = "requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class RefundRequestStatus(StrEnum):
    """Lifecycle status of a refund request."""

    SUBMITTED = "submitted"
    NEEDS_INFORMATION = "needs_information"
    AWAITING_HUMAN_APPROVAL = "awaiting_human_approval"
    RISK_REVIEW = "risk_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RECONCILIATION_REQUIRED = "reconciliation_required"


class RefundApprovalDecision(StrEnum):
    """Human reviewer decision on a refund request."""

    APPROVED = "approved"
    REJECTED = "rejected"


class RefundAuthorizationStatus(StrEnum):
    """One-time execution authorization status."""

    ACTIVE = "active"
    CONSUMED = "consumed"
    EXPIRED = "expired"
    REVOKED = "revoked"


class RefundExecutionStatus(StrEnum):
    """Durable payment-provider refund execution status."""

    SUBMITTED = "submitted"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RECONCILIATION_REQUIRED = "reconciliation_required"


class ReconciliationStatus(StrEnum):
    """Reconciliation status for a refund execution."""

    NOT_NEEDED = "not_needed"
    PENDING = "pending"
    RECONCILED = "reconciled"
    DISCREPANCY = "discrepancy"


class NotificationEventType(StrEnum):
    """Supported refund lifecycle notification event types."""

    REFUND_REQUEST_RECEIVED = "refund_request_received"
    ADDITIONAL_INFO_REQUESTED = "additional_info_requested"
    REFUND_APPROVED = "refund_approved"
    REFUND_REJECTED = "refund_rejected"
    REFUND_EXECUTED = "refund_executed"
    RECONCILIATION_PENDING = "reconciliation_pending"
    REVIEWER_APPROVAL_REQUESTED = "reviewer_approval_requested"


class NotificationChannel(StrEnum):
    """Supported notification delivery channels."""

    IN_APP = "in_app"
    EMAIL = "email"


class NotificationOutboxStatus(StrEnum):
    """Transactional outbox delivery status."""

    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"
