"""Razorpay test-mode payment provider adapter."""

import hashlib
import hmac
import logging
import re
from datetime import UTC, datetime

import httpx
from refundos_database import PaymentAttemptStatus, RefundExecutionStatus

from refundos_api.payments.adapter import (
    PaymentOrderResult,
    PaymentOutcomeUnknown,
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


# Never persist free text, metadata or arbitrary identifiers from a provider error.
_REFUND_HINTS = {
    "authentication": "Verify the active test account and credentials.",
    "key/secret": "Verify the active test account and credentials.",
    "not enough balance": "Check the merchant refund balance.",
    "insufficient balance": "Check the merchant refund balance.",
    "does not have enough balance": "Check the merchant refund balance.",
    "greater than amount captured": "Check the remaining captured amount.",
    "amount must be at least": "Check the minimum refund amount.",
    "amount must be an integer": "Use integer currency subunits.",
    "selected speed is invalid": "Check refund speed.",
    "not a valid id": "Check the captured payment ID.",
    "payment status should be captured": "Verify payment capture.",
    "not supported for this payment method": "Check payment method eligibility.",
    "refunds cannot be created": "Check account refund permissions.",
    "dispute": "Check open disputes.",
    "idempotency": "Compare the original refund key and request body.",
    "already been processed": "Check existing refunds before proceeding.",
    "fully refunded": "Check existing refunds before proceeding.",
    "duplicate receipt": "Check existing refunds before proceeding.",
    "operation is in progress": "Check pending payment operations.",
}
_SAFE_ERROR_FIELDS = {
    "code": {"BAD_REQUEST_ERROR", "GATEWAY_ERROR", "SERVER_ERROR"},
    "source": {"business", "customer", "bank", "gateway", "internal", "razorpay"},
    "step": {"payment_initiation", "refund_initiation", "refund_processing"},
    "reason": {
        "input_validation_failed",
        "insufficient_balance",
        "payment_not_captured",
        "payment_already_refunded",
        "invalid_request_error",
        "refund_failed",
        "insufficient_funds",
        "server_error",
        "payment_failed",
    },
    "field": {"amount", "payment_id", "speed", "receipt", "notes", "X-Refund-Idempotency"},
}


def _refund_json(response: httpx.Response) -> dict[str, object]:
    try:
        body = response.json()
    except (ValueError, RecursionError):
        return {}
    return body if isinstance(body, dict) else {}


def _refund_error(response: httpx.Response) -> PaymentProviderError:
    error = _refund_json(response).get("error")
    if not isinstance(error, dict):
        error = {}
    details = [
        f"{key}={error[key]}"
        for key, allowed in _SAFE_ERROR_FIELDS.items()
        if isinstance(error.get(key), str) and error[key] in allowed
    ]
    raw = error.get("description")
    description = raw.lower() if isinstance(raw, str) else ""
    hint = next(
        (msg for phrase, msg in _REFUND_HINTS.items() if phrase in description),
        "Check the payment and refund history in Razorpay.",
    )
    status = response.status_code
    message = " ".join([f"Razorpay refund HTTP {status}.", *details, hint])
    if (
        any(
            phrase in description
            for phrase in (
                "fully refunded",
                "already been processed",
                "duplicate receipt",
            )
        )
        or error.get("reason") == "payment_already_refunded"
    ):
        return PaymentOutcomeUnknown(message, code="refund_review_required")
    if (
        status >= 500
        or status < 400
        or status in (408, 409, 425, 429)
        or ("operation is in progress" in description)
    ):
        return PaymentOutcomeUnknown(message, code="refund_uncertain")
    return PaymentProviderError(message, code="refund_rejected")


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
        if not re.fullmatch(r"[A-Za-z0-9_-]{10,}", idempotency_key):
            raise PaymentProviderError("Invalid refund key", code="invalid_refund_key")
        if not re.fullmatch(r"pay_[A-Za-z0-9_]+", provider_payment_id):
            raise PaymentProviderError("Invalid payment ID", code="invalid_payment_id")
        if type(amount_minor) is not int or amount_minor <= 0:
            raise PaymentProviderError("Invalid refund amount", code="invalid_refund_amount")
        payload: dict[str, object] = {"amount": amount_minor, "speed": "normal"}
        if notes:
            payload["notes"] = notes
        headers = {"X-Refund-Idempotency": idempotency_key}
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

        if not resp.is_success:
            raise _refund_error(resp)

        data = _refund_json(resp)
        refund_id = data.get("id")
        if (
            not isinstance(refund_id, str)
            or not re.fullmatch(r"rfnd_[a-zA-Z0-9_]{1,123}", refund_id)
            or data.get("payment_id") != provider_payment_id
            or type(data.get("amount")) is not int
            or data.get("amount") != amount_minor
            or data.get("currency") != currency
        ):
            raise PaymentOutcomeUnknown(
                "Unexpected Razorpay refund response. Verify the payment in Razorpay.",
                code="refund_review_required" if refund_id else "refund_response_invalid",
            )
        return RefundOrderResult(
            provider=self.provider_name,
            provider_refund_id=refund_id,
            status=normalize_razorpay_refund_status(str(data.get("status", "pending"))),
            amount_minor=amount_minor,
            currency=currency,
        )

    async def fetch_refund_status(
        self,
        *,
        provider_refund_id: str,
        provider_payment_id: str | None = None,
    ) -> RefundStatusResult:
        """Fetch a Razorpay refund's status for reconciliation."""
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

        data = _refund_json(resp)
        if data.get("id") != provider_refund_id or (
            provider_payment_id and data.get("payment_id") != provider_payment_id
        ):
            raise PaymentProviderError("Unexpected refund status", code="refund_response_invalid")
        status = normalize_razorpay_refund_status(str(data.get("status", "pending")))
        amount, currency = data.get("amount"), data.get("currency")
        return RefundStatusResult(
            amount_minor=amount if type(amount) is int else None,
            currency=currency if isinstance(currency, str) else None,
            provider=self.provider_name,
            provider_refund_id=provider_refund_id,
            status=status,
            failure_reason="Check the failed refund in Razorpay."
            if status == RefundExecutionStatus.FAILED
            else None,
        )
