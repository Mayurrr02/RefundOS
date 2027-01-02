"""Keep refund and return history lookups bounded as order volume grows."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from refundos_api.services import load_refund_request_responses, serialize_return_requests
from refundos_database import RefundRequest, ReturnRequest
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("count", "batches"), [(0, 0), (100, 1), (1001, 2)])
async def test_history_query_counts_and_order(count: int, batches: int) -> None:
    session = AsyncMock(spec=AsyncSession)
    session.scalars.return_value = []
    now = datetime.now(UTC)
    common = dict(
        tenant_id=uuid4(),
        customer_id=uuid4(),
        order_id=uuid4(),
        reason="Damaged item",
        created_at=now,
        updated_at=now,
    )
    refunds = [
        RefundRequest(
            **common,
            id=uuid4(),
            policy_id=uuid4(),
            policy_version=1,
            currency="INR",
            status="submitted",
            idempotency_key=str(uuid4()),
        )
        for _ in range(count)
    ]
    responses = await load_refund_request_responses(session, refunds)
    assert [r.id for r in responses] == [r.id for r in refunds]
    assert session.scalars.await_count == batches * 3

    session.reset_mock()
    returns = [ReturnRequest(**common, id=uuid4(), status="requested") for _ in range(count)]
    history = await serialize_return_requests(session, returns)
    assert [r.id for r in history] == [r.id for r in returns]
    assert session.scalars.await_count == batches
