"""Unit tests for Phase 2 commerce state machine, totals, and Razorpay adapter."""

import hashlib
import hmac

import httpx
import pytest
from pydantic import ValidationError
from refundos_api.config import Settings
from refundos_api.payments import (
    PaymentProviderError,
    RazorpayTestAdapter,
    normalize_razorpay_status,
)
from refundos_api.routers.commerce_helpers import calculate_order_totals
from refundos_database import OrderStatus, PaymentAttemptStatus, can_transition_order

pytestmark = pytest.mark.unit


def test_order_state_machine_transitions() -> None:
    assert can_transition_order(OrderStatus.PENDING_PAYMENT, OrderStatus.PAID) is True
    assert can_transition_order(OrderStatus.PENDING_PAYMENT, OrderStatus.PAYMENT_FAILED) is True
    assert can_transition_order(OrderStatus.PAYMENT_FAILED, OrderStatus.PAID) is True
    assert can_transition_order(OrderStatus.PAID, OrderStatus.FULFILLED) is True
    assert can_transition_order(OrderStatus.PAID, OrderStatus.PAYMENT_FAILED) is False
    assert can_transition_order(OrderStatus.FULFILLED, OrderStatus.CANCELLED) is False
    assert can_transition_order("unknown", OrderStatus.PAID) is False


def test_calculate_order_totals_uses_integer_minor_units() -> None:
    assert calculate_order_totals(0) == (0, 0, 0)
    # Below 100000 -> 18% tax + 5000 shipping
    assert calculate_order_totals(50_000) == (9_000, 5_000, 64_000)
    # At/above 100000 -> 18% tax + 0 shipping
    assert calculate_order_totals(100_000) == (18_000, 0, 118_000)


def test_rejects_live_razorpay_keys_in_settings_and_adapter() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            database_url="postgresql+asyncpg://test:test@localhost:5432/test_db",
            redis_url="redis://localhost:6379/0",
            razorpay_key_id="rzp_live_123456",
        )

    with pytest.raises(ValueError, match="Live Razorpay keys"):
        RazorpayTestAdapter(
            key_id="rzp_live_123456",
            key_secret="secret",
            webhook_secret="whsec",
        )


def test_razorpay_webhook_signature_verification() -> None:
    secret = "test_webhook_secret_123"
    adapter = RazorpayTestAdapter(
        key_id="rzp_test_123",
        key_secret="test_secret",
        webhook_secret=secret,
    )
    raw_body = b'{"event":"payment.captured"}'
    valid_sig = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()

    assert adapter.verify_webhook_signature(raw_body=raw_body, signature=valid_sig) is True
    assert adapter.verify_webhook_signature(raw_body=raw_body, signature="bad-sig") is False
    assert adapter.verify_webhook_signature(raw_body=raw_body, signature="") is False


async def test_razorpay_adapter_create_order_and_fetch_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/orders":
            return httpx.Response(
                200,
                json={
                    "id": "order_rzp_001",
                    "amount": 64000,
                    "currency": "INR",
                    "status": "created",
                    "created_at": 1700000000,
                },
            )
        if request.method == "GET" and request.url.path == "/v1/payments/pay_rzp_001":
            return httpx.Response(
                200,
                json={
                    "id": "pay_rzp_001",
                    "order_id": "order_rzp_001",
                    "status": "captured",
                },
            )
        return httpx.Response(400, json={"error": "bad"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = RazorpayTestAdapter(
            key_id="rzp_test_123",
            key_secret="test_secret",
            webhook_secret="whsec",
            http_client=client,
        )
        order_res = await adapter.create_order(
            amount_minor=64_000,
            currency="INR",
            receipt="ORD-1",
            idempotency_key="idem-12345678",
        )
        assert order_res.provider_order_id == "order_rzp_001"
        assert order_res.status == PaymentAttemptStatus.PENDING

        pay_res = await adapter.fetch_payment_status(provider_payment_id="pay_rzp_001")
        assert pay_res.status == PaymentAttemptStatus.CAPTURED
        assert pay_res.provider_order_id == "order_rzp_001"


async def test_razorpay_adapter_raises_on_provider_error() -> None:
    transport = httpx.MockTransport(lambda _req: httpx.Response(502, json={"error": "down"}))
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = RazorpayTestAdapter(
            key_id="rzp_test_123",
            key_secret="test_secret",
            webhook_secret="whsec",
            http_client=client,
        )
        with pytest.raises(PaymentProviderError):
            await adapter.create_order(
                amount_minor=1000,
                currency="INR",
                receipt="ORD-ERR",
                idempotency_key="idem-err-1234",
            )


def test_normalize_razorpay_status() -> None:
    assert normalize_razorpay_status("created") == PaymentAttemptStatus.PENDING
    assert normalize_razorpay_status("authorized") == PaymentAttemptStatus.AUTHORIZED
    assert normalize_razorpay_status("captured") == PaymentAttemptStatus.CAPTURED
    assert normalize_razorpay_status("failed") == PaymentAttemptStatus.FAILED
