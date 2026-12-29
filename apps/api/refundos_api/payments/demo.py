"""Offline simulation only. No network calls, gateway credentials or real funds."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from refundos_database import PaymentAttemptStatus, RefundExecutionStatus

from refundos_api.payments.adapter import (
    PaymentOrderResult,
    PaymentProviderError,
    PaymentStatusResult,
    RefundOrderResult,
    RefundStatusResult,
)


class DemoPaymentAdapter:
    provider_name = "demo"

    async def create_order(
        self, *, amount_minor: int, currency: str, receipt: str, idempotency_key: str
    ) -> PaymentOrderResult:
        reference = uuid5(NAMESPACE_URL, f"demo:{receipt}:{idempotency_key}").hex
        return PaymentOrderResult(
            provider=self.provider_name,
            provider_order_id=f"order_demo_{reference}",
            provider_payment_id=f"pay_demo_{reference}",
            amount_minor=amount_minor,
            currency=currency,
            status=PaymentAttemptStatus.CAPTURED,
            provider_created_at=datetime.now(UTC),
        )

    async def fetch_payment_status(self, *, provider_payment_id: str) -> PaymentStatusResult:
        # Only the application's persisted capture is authoritative for demo payments.
        raise PaymentProviderError("Demo payments have no external status service")

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        return False

    async def create_refund(
        self,
        *,
        provider_payment_id: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        notes: dict[str, str] | None = None,
    ) -> RefundOrderResult:
        if not provider_payment_id.startswith("pay_demo_"):
            raise PaymentProviderError("Only simulated payments can be refunded in demo mode")
        reference = uuid5(NAMESPACE_URL, f"{provider_payment_id}:{idempotency_key}").hex
        return RefundOrderResult(
            provider=self.provider_name,
            provider_refund_id=f"rfnd_demo_{reference}",
            amount_minor=amount_minor,
            currency=currency,
            status=RefundExecutionStatus.SUCCEEDED,
        )

    async def fetch_refund_status(
        self, *, provider_refund_id: str, provider_payment_id: str | None = None
    ) -> RefundStatusResult:
        raise PaymentProviderError("Demo refunds have no external status service")
