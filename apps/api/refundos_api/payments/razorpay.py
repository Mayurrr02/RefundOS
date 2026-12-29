"""Razorpay test-mode payment provider adapter."""

import hashlib
import hmac
import logging
from datetime import UTC, datetime

import httpx
from refundos_database import PaymentAttemptStatus, RefundExecutionStatus

from refundos_api.payments.adapter import (
    PaymentOrderResult,
    PaymentProviderError,
    PaymentProviderTimeoutError,
    PaymentStatusResult,
    RefundOrderResult,
    RefundStatusResult,
)

logger = logging.getLogger(__name__)

_RAZORPAY_STATUS_MAP: dict[str, PaymentAttemptStatus] = {
    "created": PaymentAttemptStatus.PENDING,
    "attempted": PaymentAttemptStatus.PENDING,
    "authorized": PaymentAttemptStatus.AUTHORIZED,
    "captured": PaymentAttemptStatus.CAPTURED,
    "paid": PaymentAttemptStatus.CAPTURED,
    "failed": PaymentAttemptStatus.FAILED,
    "cancelled": PaymentAttemptStatus.CANCELLED,
}


def normalize_razorpay_status(provider_status: str) -> PaymentAttemptStatus:
    """Map a Razorpay order/payment status string to PaymentAttemptStatus."""
    return _RAZORPAY_STATUS_MAP.get(provider_status.strip().lower(), PaymentAttemptStatus.PENDING)


_RAZORPAY_REFUND_STATUS_MAP: dict[str, RefundExecutionStatus] = {
    "pending": RefundExecutionStatus.PROCESSING,
    "created": RefundExecutionStatus.SUBMITTED,
    "processed": RefundExecutionStatus.SUCCEEDED,
    "failed": RefundExecutionStatus.FAILED,
}


def normalize_razorpay_refund_status(provider_status: str) -> RefundExecutionStatus:
    """Map a Razorpay refund status string to RefundExecutionStatus."""
    return _RAZORPAY_REFUND_STATUS_MAP.get(
        provider_status.strip().lower(),
        RefundExecutionStatus.PROCESSING,
    )


class RazorpayTestAdapter:
    """Razorpay sandbox/test-mode adapter using Razorpay REST API + HMAC-SHA256 webhooks."""

    provider_name = "razorpay"

    def __init__(
        self,
        *,
        key_id: str,
        key_secret: str,
        webhook_secret: str,
        base_url: str = "https://api.razorpay.com/v1",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if key_id.strip().startswith("rzp_live_"):
            raise ValueError("Live Razorpay keys (rzp_live_*) are prohibited")
        self._key_id = key_id.strip()
        self._key_secret = key_secret
        self._webhook_secret = webhook_secret
        self._base_url = base_url.rstrip("/")
        self._http_client = http_client

    def _require_api_credentials(self) -> tuple[str, str]:
        if not self._key_id or not self._key_secret:
            raise PaymentProviderError(
                "Razorpay test credentials are not configured",
                code="payment_not_configured",
            )
        return self._key_id, self._key_secret

    async def create_order(
        self,
        *,
        amount_minor: int,
        currency: str,
        receipt: str,
        idempotency_key: str,
    ) -> PaymentOrderResult:
        """Create a Razorpay order in test mode."""
        key_id, key_secret = self._require_api_credentials()
        payload = {
            "amount": amount_minor,
            "currency": currency,
            "receipt": receipt[:40],
        }
        headers = {"X-Razorpay-Idempotency": idempotency_key}

        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    f"{self._base_url}/orders",
                    json=payload,
                    headers=headers,
                    auth=(key_id, key_secret),
                )
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(
                        f"{self._base_url}/orders",
                        json=payload,
                        headers=headers,
                        auth=(key_id, key_secret),
                    )
        except httpx.HTTPError as exc:
            logger.warning("Razorpay create_order HTTP transport error")
            raise PaymentProviderError(
                "Payment provider communication failed",
                code="payment_transport_error",
            ) from exc

        if resp.status_code >= 400:
            logger.warning(
                "Razorpay create_order rejected",
                extra={"extra_fields": {"status_code": resp.status_code}},
            )
            raise PaymentProviderError(
                f"Payment provider rejected order creation (HTTP {resp.status_code})",
                code="payment_order_rejected",
            )

        data = resp.json()
        created_ts = data.get("created_at")
        created_at = (
            datetime.fromtimestamp(int(created_ts), tz=UTC)
            if isinstance(created_ts, int | float)
            else None
        )
        return PaymentOrderResult(
            provider=self.provider_name,
            provider_order_id=str(data["id"]),
            status=normalize_razorpay_status(str(data.get("status", "created"))),
            amount_minor=int(data.get("amount", amount_minor)),
            currency=str(data.get("currency", currency)),
            provider_created_at=created_at,
        )

    async def fetch_payment_status(self, *, provider_payment_id: str) -> PaymentStatusResult:
        """Fetch a Razorpay payment's status."""
        key_id, key_secret = self._require_api_credentials()
        try:
            if self._http_client is not None:
                resp = await self._http_client.get(
                    f"{self._base_url}/payments/{provider_payment_id}",
                    auth=(key_id, key_secret),
                )
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(
                        f"{self._base_url}/payments/{provider_payment_id}",
                        auth=(key_id, key_secret),
                    )
        except httpx.HTTPError as exc:
            logger.warning("Razorpay fetch_payment_status HTTP transport error")
            raise PaymentProviderError(
                "Payment provider communication failed",
                code="payment_transport_error",
            ) from exc

        if resp.status_code >= 400:
            raise PaymentProviderError(
                f"Payment provider returned HTTP {resp.status_code}",
                code="payment_fetch_failed",
            )

        data = resp.json()
        norm_status = normalize_razorpay_status(str(data.get("status", "created")))
        captured_at = datetime.now(UTC) if norm_status == PaymentAttemptStatus.CAPTURED else None
        return PaymentStatusResult(
            provider=self.provider_name,
            provider_payment_id=str(data["id"]),
            provider_order_id=data.get("order_id"),
            status=norm_status,
            failure_reason=data.get("error_description"),
            provider_captured_at=captured_at,
        )

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        """Verify X-Razorpay-Signature using HMAC-SHA256."""
        if not self._webhook_secret or not signature:
            return False
        expected = hmac.new(
            self._webhook_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    async def create_refund(
        self,
        *,
        provider_payment_id: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        notes: dict[str, str] | None = None,
    ) -> RefundOrderResult:
        """Initiate a refund against a captured Razorpay payment in test mode."""
        key_id, key_secret = self._require_api_credentials()
        payload: dict[str, object] = {
            "amount": amount_minor,
            "notes": notes or {},
        }
        headers = {"X-Razorpay-Idempotency": idempotency_key}
        url = f"{self._base_url}/payments/{provider_payment_id}/refund"

        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    url,
                    json=payload,
                    headers=headers,
                    auth=(key_id, key_secret),
                )
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(
                        url,
                        json=payload,
                        headers=headers,
                        auth=(key_id, key_secret),
                    )
        except httpx.TimeoutException as exc:
            logger.warning("Razorpay create_refund timed out; reconciliation required")
            raise PaymentProviderTimeoutError() from exc
        except httpx.HTTPError as exc:
            logger.warning("Razorpay create_refund transport error; reconciliation required")
            raise PaymentProviderTimeoutError("Payment provider transport error") from exc

        if resp.status_code >= 400:
            logger.warning(
                "Razorpay create_refund rejected",
                extra={"extra_fields": {"status_code": resp.status_code}},
            )
            raise PaymentProviderError(
                f"Payment provider rejected refund (HTTP {resp.status_code})",
                code="refund_rejected",
            )

        data = resp.json()
        return RefundOrderResult(
            provider=self.provider_name,
            provider_refund_id=str(data["id"]),
            status=normalize_razorpay_refund_status(str(data.get("status", "pending"))),
            amount_minor=int(data.get("amount", amount_minor)),
            currency=str(data.get("currency", currency)),
        )

    async def fetch_refund_status(
        self,
        *,
        provider_refund_id: str,
        provider_payment_id: str | None = None,
    ) -> RefundStatusResult:
        """Fetch a Razorpay refund's status for reconciliation."""
        _ = provider_payment_id
        key_id, key_secret = self._require_api_credentials()
        url = f"{self._base_url}/refunds/{provider_refund_id}"
        try:
            if self._http_client is not None:
                resp = await self._http_client.get(url, auth=(key_id, key_secret))
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(url, auth=(key_id, key_secret))
        except httpx.TimeoutException as exc:
            raise PaymentProviderTimeoutError() from exc
        except httpx.HTTPError as exc:
            raise PaymentProviderTimeoutError("Payment provider transport error") from exc

        if resp.status_code >= 400:
            raise PaymentProviderError(
                f"Payment provider returned HTTP {resp.status_code}",
                code="refund_fetch_failed",
            )

        data = resp.json()
        return RefundStatusResult(
            provider=self.provider_name,
            provider_refund_id=str(data["id"]),
            status=normalize_razorpay_refund_status(str(data.get("status", "pending"))),
            failure_reason=data.get("error_description"),
        )
