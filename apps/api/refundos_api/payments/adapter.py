"""Payment provider adapter interface and normalized result types."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from refundos_database import PaymentAttemptStatus, RefundExecutionStatus


class PaymentProviderError(Exception):
    """Raised when an external payment provider call fails or is misconfigured."""

    def __init__(self, message: str, *, code: str = "payment_provider_error") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PaymentOutcomeUnknown(PaymentProviderError):
    """The operation might have succeeded. Keep the authorized balance reserved."""


class PaymentProviderTimeoutError(PaymentOutcomeUnknown):
    """Raised when a payment/refund call times out or has an ambiguous transport outcome."""

    def __init__(self, message: str = "Payment provider request timed out") -> None:
        super().__init__(message, code="provider_timeout")


@dataclass(frozen=True, slots=True)
class PaymentOrderResult:
    """Normalized result of creating a payment order with a provider."""

    provider: str
    provider_order_id: str
    status: PaymentAttemptStatus
    amount_minor: int
    currency: str
    provider_created_at: datetime | None = None
    provider_payment_id: str | None = None


@dataclass(frozen=True, slots=True)
class PaymentStatusResult:
    """Normalized result of querying a payment's status from a provider."""

    provider: str
    provider_payment_id: str
    provider_order_id: str | None
    status: PaymentAttemptStatus
    failure_reason: str | None = None
    provider_captured_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RefundOrderResult:
    """Normalized result of initiating a refund with a provider."""

    provider: str
    provider_refund_id: str
    status: RefundExecutionStatus
    amount_minor: int
    currency: str


@dataclass(frozen=True, slots=True)
class RefundStatusResult:
    """Normalized result of querying a refund's status from a provider."""

    provider: str
    provider_refund_id: str
    status: RefundExecutionStatus
    failure_reason: str | None = None
    amount_minor: int | None = None
    currency: str | None = None


class PaymentProviderAdapter(Protocol):
    """Protocol implemented by all payment provider adapters."""

    provider_name: str

    async def create_order(
        self,
        *,
        amount_minor: int,
        currency: str,
        receipt: str,
        idempotency_key: str,
    ) -> PaymentOrderResult:
        """Create a payment order with the provider."""
        ...

    async def fetch_payment_status(self, *, provider_payment_id: str) -> PaymentStatusResult:
        """Fetch current payment status from the provider."""
        ...

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        """Verify an incoming webhook HMAC signature."""
        ...

    async def create_refund(
        self,
        *,
        provider_payment_id: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        notes: dict[str, str] | None = None,
    ) -> RefundOrderResult:
        """Initiate a refund against a captured payment."""
        ...

    async def fetch_refund_status(
        self,
        *,
        provider_refund_id: str,
        provider_payment_id: str | None = None,
    ) -> RefundStatusResult:
        """Fetch current refund status from the provider for reconciliation."""
        ...
