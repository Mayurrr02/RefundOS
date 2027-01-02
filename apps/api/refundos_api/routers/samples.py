"""Read-only examples. No customer, payment or order records are created."""

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter
from refundos_policy_engine import (
    PolicySnapshotInput,
    RefundEvaluationInput,
    RefundPolicyOutcome,
    evaluate_refund_policy,
)

router = APIRouter(tags=["Demo"])


@router.get("/samples/{sample}/refund")
def sample_refund(sample: Literal["shirt", "jeans"]) -> RefundPolicyOutcome:
    """Evaluate a full refund on a fictional paid order using a $50 threshold."""
    amount = 2500 if sample == "shirt" else 11500
    now = datetime.now(UTC)
    tenant, customer = uuid4(), uuid4()
    result = evaluate_refund_policy(
        RefundEvaluationInput(
            tenant_id=tenant,
            request_tenant_id=tenant,
            order_tenant_id=tenant,
            customer_id=customer,
            order_customer_id=customer,
            refund_request_id=uuid4(),
            order_status="paid",
            order_currency="USD",
            requested_currency="USD",
            order_created_at=now,
            evaluated_at=now,
            order_subtotal_minor=amount,
            order_tax_minor=0,
            order_shipping_minor=0,
            order_total_minor=amount,
            payment_captured=True,
            payment_currency="USD",
            payment_captured_amount_minor=amount,
            requested_amount_minor=amount,
            total_order_count_for_customer=1,
            policy=PolicySnapshotInput(
                policy_id=uuid4(), version=1, auto_refund_threshold_minor=5000
            ),
        )
    )
    return result.outcome
