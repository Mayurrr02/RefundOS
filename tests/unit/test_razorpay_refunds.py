"""Razorpay wire contract and trust boundary. All HTTP traffic uses MockTransport."""

import json
from uuid import uuid4

import httpx
import pytest
from refundos_api.payments import (
    PaymentOutcomeUnknown,
    PaymentProviderError,
    RazorpayTestAdapter,
)
from refundos_api.services.refunds import _refund_key
from refundos_database import PaymentAttempt, RefundRequest

pytestmark = pytest.mark.unit


def _adapter(client: httpx.AsyncClient) -> RazorpayTestAdapter:
    return RazorpayTestAdapter(
        key_id="rzp_test_example",
        key_secret="test-only",
        webhook_secret="unused",
        http_client=client,
    )


async def _submit(adapter: RazorpayTestAdapter, key: str = "refund_mock_123") -> None:
    await adapter.create_refund(
        provider_payment_id="pay_test123", amount_minor=354000, currency="INR", idempotency_key=key
    )


async def test_identical_normal_refund_on_replay() -> None:
    calls: list[httpx.Request] = []
    payment = PaymentAttempt(id=uuid4(), provider="razorpay")
    req = RefundRequest(id=uuid4(), tenant_id=uuid4(), idempotency_key="client:key/1")
    key = _refund_key(req, payment)
    req.id = uuid4()  # Same submission after a lost local commit.
    assert key == _refund_key(req, payment)
    req.idempotency_key = "client:key/2"
    assert key != _refund_key(req, payment)

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("lost response")
        return httpx.Response(
            200,
            json={
                "id": "rfnd_123",
                "payment_id": "pay_test123",
                "amount": 354000,
                "currency": "INR",
                "status": "processed",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        adapter = _adapter(client)
        with pytest.raises(PaymentOutcomeUnknown):
            await _submit(adapter, key)
        await _submit(adapter, key)
    assert len(calls) == 2
    assert calls[0].content == calls[1].content
    for call in calls:
        assert call.method == "POST"
        assert str(call.url) == "https://api.razorpay.com/v1/payments/pay_test123/refund"
        assert call.headers["X-Refund-Idempotency"] == key
        assert "X-Razorpay-Idempotency" not in call.headers
        assert len(key) >= 10 and key.isascii() and key.replace("_", "").isalnum()
        assert json.loads(call.content) == {"amount": 354000, "speed": "normal"}


@pytest.mark.parametrize("key", ["refund:unsafe", "too_short", "invalid\nheader"])
async def test_invalid_key_never_sent(key: str) -> None:
    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("invalid key reached provider")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        with pytest.raises(PaymentProviderError, match="Invalid refund key"):
            await _submit(_adapter(client), key)


@pytest.mark.parametrize("status", [200, 201, 204, 302, 408, 409, 429, 500, 502, 503])
async def test_ambiguous_http_or_malformed_success_keeps_balance_reserved(status: int) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=b"invalid provider response")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(PaymentOutcomeUnknown):
            await _submit(_adapter(client))


async def test_error_allowlist_never_reflects_untrusted_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    unsafe = "alice@example.com / 9876543210 / rzp_test_private / Bearer abc"

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "BAD_REQUEST_ERROR",
                    "reason": "input_validation_failed",
                    "description": "Your account does not have enough balance " + unsafe,
                    "field": "amount",
                    "source": unsafe,
                    "step": ["secret"],
                    "metadata": {"token": unsafe},
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(PaymentProviderError) as exc:
            await _submit(_adapter(client))
    assert exc.value.code == "refund_rejected"
    assert str(exc.value) == (
        "Razorpay refund HTTP 400. code=BAD_REQUEST_ERROR reason=input_validation_failed "
        "field=amount Check the merchant refund balance."
    )
    assert unsafe not in caplog.text


async def test_duplicate_report_requires_manual_review() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json={"error": {"description": "The payment has been fully refunded already."}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(PaymentOutcomeUnknown) as exc:
            await _submit(_adapter(client))
    assert exc.value.code == "refund_review_required"


@pytest.mark.parametrize(
    "change", [{"amount": 1}, {"currency": "USD"}, {"payment_id": "pay_other"}]
)
async def test_mismatched_success_needs_review(change: dict[str, object]) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "rfnd_123",
                "payment_id": "pay_test123",
                "amount": 354000,
                "currency": "INR",
                "status": "processed",
                **change,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(PaymentOutcomeUnknown) as exc:
            await _submit(_adapter(client))
    assert exc.value.code == "refund_review_required"


async def test_status_lookup_suppresses_provider_description() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v1/refunds/rfnd_123"
        return httpx.Response(
            200,
            json={
                "id": "rfnd_123",
                "payment_id": "pay_test123",
                "status": "failed",
                "amount": 300000,
                "currency": "INR",
                "error_description": "alice@example.com / 9876543210",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await _adapter(client).fetch_refund_status(
            provider_refund_id="rfnd_123", provider_payment_id="pay_test123"
        )
    assert result.failure_reason == "Check the failed refund in Razorpay."
    assert (result.amount_minor, result.currency) == (300000, "INR")
