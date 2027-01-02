"""Unit tests for Phase 3 deterministic policy engine and Razorpay refund adapter."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from refundos_api.payments import (
    PaymentProviderError,
    PaymentProviderTimeoutError,
    RazorpayTestAdapter,
)
from refundos_database import (
    RefundExecutionStatus,
    RefundRequestStatus,
    can_transition_refund_request,
)
from refundos_policy_engine import (
    PolicyOrderItemInput,
    PolicyReturnItemInput,
    PolicySnapshotInput,
    RefundEvaluationInput,
    RefundPolicyOutcome,
    evaluate_refund_policy,
)

pytestmark = pytest.mark.unit


def _base_input(
    *,
    threshold: int = 500_000,
    captured_amount: int = 400_000,
    requested_amount: int | None = None,
    prior_refunded: int = 0,
    pending_amount: int = 0,
    order_days_ago: int = 2,
    payment_captured: bool = True,
    order_status: str = "paid",
    requested_currency: str = "INR",
    require_evidence_above: int | None = None,
    evidence_provided: bool = False,
    evidence_consistent: bool = True,
    prior_refund_count: int = 0,
    total_order_count: int = 1,
    has_duplicate: bool = False,
    return_items: tuple[PolicyReturnItemInput, ...] = (),
    order_items: tuple[PolicyOrderItemInput, ...] = (),
) -> RefundEvaluationInput:
    tenant_id = uuid4()
    customer_id = uuid4()
    now = datetime.now(UTC)
    return RefundEvaluationInput(
        tenant_id=tenant_id,
        refund_request_id=uuid4(),
        request_tenant_id=tenant_id,
        order_tenant_id=tenant_id,
        customer_id=customer_id,
        order_customer_id=customer_id,
        order_status=order_status,
        order_currency="INR",
        requested_currency=requested_currency,
        order_created_at=now - timedelta(days=order_days_ago),
        evaluated_at=now,
        order_subtotal_minor=338_983,
        order_tax_minor=61_017,
        order_shipping_minor=0,
        order_total_minor=400_000,
        payment_captured=payment_captured,
        payment_currency="INR",
        payment_captured_amount_minor=captured_amount,
        prior_refunded_amount_minor=prior_refunded,
        pending_refund_amount_minor=pending_amount,
        has_duplicate_active_request=has_duplicate,
        prior_refund_count_for_customer=prior_refund_count,
        total_order_count_for_customer=total_order_count,
        order_items=order_items,
        return_items=return_items,
        requested_amount_minor=requested_amount,
        evidence_provided=evidence_provided,
        evidence_consistent=evidence_consistent,
        policy=PolicySnapshotInput(
            policy_id=uuid4(),
            version=1,
            auto_refund_threshold_minor=threshold,
            return_window_days=30,
            require_evidence_above_minor=require_evidence_above,
        ),
    )


def test_auto_approved_at_or_below_5000_inr_threshold() -> None:
    res = evaluate_refund_policy(_base_input(captured_amount=500_000))
    assert res.outcome == RefundPolicyOutcome.AUTO_APPROVED
    assert res.eligible is True
    assert res.approved_amount_minor == 500_000
    assert res.requires_human_approval is False


def test_above_threshold_requires_human_approval() -> None:
    res = evaluate_refund_policy(_base_input(captured_amount=600_000))
    assert res.outcome == RefundPolicyOutcome.AWAITING_HUMAN_APPROVAL
    assert res.eligible is True
    assert res.approved_amount_minor == 600_000
    assert res.requires_human_approval is True


def test_ineligible_cases_are_rejected() -> None:
    assert (
        evaluate_refund_policy(_base_input(payment_captured=False)).outcome
        == RefundPolicyOutcome.REJECTED
    )
    assert (
        evaluate_refund_policy(_base_input(order_status="pending_payment")).outcome
        == RefundPolicyOutcome.REJECTED
    )
    assert (
        evaluate_refund_policy(_base_input(order_days_ago=31)).outcome
        == RefundPolicyOutcome.REJECTED
    )
    assert (
        evaluate_refund_policy(_base_input(requested_currency="USD")).outcome
        == RefundPolicyOutcome.REJECTED
    )
    assert (
        evaluate_refund_policy(_base_input(has_duplicate=True)).outcome
        == RefundPolicyOutcome.REJECTED
    )
    assert (
        evaluate_refund_policy(_base_input(captured_amount=100_000, prior_refunded=100_000)).outcome
        == RefundPolicyOutcome.REJECTED
    )


def test_partial_return_calculation_with_proportional_tax() -> None:
    oi_id = uuid4()
    oi = PolicyOrderItemInput(
        order_item_id=oi_id,
        product_id=uuid4(),
        unit_price_minor=100_000,
        quantity_purchased=2,
        quantity_previously_returned=0,
        line_total_minor=200_000,
    )
    inp = _base_input(
        captured_amount=400_000,
        order_items=(oi,),
        return_items=(PolicyReturnItemInput(order_item_id=oi_id, quantity=1),),
    )
    res = evaluate_refund_policy(inp)
    assert res.outcome == RefundPolicyOutcome.AUTO_APPROVED
    # 100_000 + floor(61_017 * 100_000 / 338_983) = 100_000 + 18_000 = 118_000
    assert res.approved_amount_minor == 118_000


def test_evidence_required_and_high_risk_never_auto_executes() -> None:
    needs_info = evaluate_refund_policy(
        _base_input(
            captured_amount=200_000, require_evidence_above=100_000, evidence_provided=False
        )
    )
    assert needs_info.outcome == RefundPolicyOutcome.NEEDS_INFORMATION

    high_risk = evaluate_refund_policy(
        _base_input(
            captured_amount=100_000,
            prior_refund_count=4,
            total_order_count=4,
        )
    )
    assert high_risk.outcome == RefundPolicyOutcome.RISK_REVIEW
    assert high_risk.requires_human_approval is True
    assert high_risk.risk_score >= 50


def test_refund_request_state_machine() -> None:
    assert (
        can_transition_refund_request(
            RefundRequestStatus.SUBMITTED,
            RefundRequestStatus.APPROVED,
        )
        is True
    )
    assert (
        can_transition_refund_request(
            RefundRequestStatus.REJECTED,
            RefundRequestStatus.SUCCEEDED,
        )
        is False
    )


async def test_razorpay_create_refund_and_timeout_handling() -> None:
    def ok_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "rfnd_test_001",
                "payment_id": "pay_123",
                "amount": 50_000,
                "currency": "INR",
                "status": "processed",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        adapter = RazorpayTestAdapter(
            key_id="rzp_test_123",
            key_secret="test_secret",
            webhook_secret="whsec",
            http_client=client,
        )
        res = await adapter.create_refund(
            provider_payment_id="pay_123",
            amount_minor=50_000,
            currency="INR",
            idempotency_key="refund_test_1",
        )
        assert res.provider_refund_id == "rfnd_test_001"
        assert res.status == RefundExecutionStatus.SUCCEEDED

    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
        adapter = RazorpayTestAdapter(
            key_id="rzp_test_123",
            key_secret="test_secret",
            webhook_secret="whsec",
            http_client=client,
        )
        with pytest.raises(PaymentProviderTimeoutError):
            await adapter.create_refund(
                provider_payment_id="pay_123",
                amount_minor=50_000,
                currency="INR",
                idempotency_key="refund_test_2",
            )

    def reject_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "bad"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(reject_handler)) as client:
        adapter = RazorpayTestAdapter(
            key_id="rzp_test_123",
            key_secret="test_secret",
            webhook_secret="whsec",
            http_client=client,
        )
        with pytest.raises(PaymentProviderError):
            await adapter.create_refund(
                provider_payment_id="pay_123",
                amount_minor=50_000,
                currency="INR",
                idempotency_key="refund_test_3",
            )


def test_media_gate_uses_stored_files_not_claims() -> None:
    base = _base_input(evidence_provided=True)
    policy = base.policy.model_copy(update={"require_photo": True, "require_video": True})
    for types, missing in [
        ((), 2),
        (("image/png",), 1),
        (("video/mp4",), 1),
        (("application/pdf",), 2),
        (("image/jpeg", "video/mp4"), 0),
    ]:
        result = evaluate_refund_policy(
            base.model_copy(update={"policy": policy, "uploaded_types": types})
        )
        if missing:
            assert result.outcome == RefundPolicyOutcome.NEEDS_INFORMATION
            assert len(result.reasons) == missing
        else:
            assert result.outcome == RefundPolicyOutcome.AWAITING_HUMAN_APPROVAL


def test_store_profile_and_minor_units() -> None:
    from refundos_api.routers.commerce_helpers import calculate_order_totals
    from refundos_api.routers.refunds import matches_header
    from refundos_shared_schemas.tenants import StoreProfile

    store = StoreProfile(
        currency="jpy",
        time_zone="Asia/Tokyo",
        tax_bps=1000,
        shipping_minor=400,
        free_shipping_minor=2000,
    )
    assert store.currency == "JPY"
    assert calculate_order_totals(1999, store) == (199, 400, 2598)
    assert calculate_order_totals(2000, store) == (200, 0, 2200)
    assert calculate_order_totals(2000) == (360, 5000, 7360)
    for invalid in [{"currency": "ZZZ"}, {"time_zone": "Not/AZone"}, {"tax_bps": -1}]:
        with pytest.raises(ValueError):
            StoreProfile.model_validate(invalid)
    assert matches_header(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00", "video/mp4")
    assert not matches_header(b"wrong", "video/mp4")


def test_restricted_product_requires_itemized_eligible_return() -> None:
    item = PolicyOrderItemInput(
        order_item_id=uuid4(),
        product_id=uuid4(),
        quantity_purchased=1,
        unit_price_minor=1000,
        line_total_minor=1000,
    )
    other = item.model_copy(update={"order_item_id": uuid4(), "product_id": uuid4()})
    inp = _base_input(order_items=(item, other))
    policy = inp.policy.model_copy(update={"restricted_product_ids": (item.product_id,)})
    inp = inp.model_copy(update={"policy": policy})
    for amount in (None, 1):
        result = evaluate_refund_policy(inp.model_copy(update={"requested_amount_minor": amount}))
        assert result.outcome == RefundPolicyOutcome.REJECTED
        assert result.rule_ids == ("restricted_product_check",)
    selected = PolicyReturnItemInput(order_item_id=other.order_item_id, quantity=1)
    assert evaluate_refund_policy(inp.model_copy(update={"return_items": (selected,)})).eligible
