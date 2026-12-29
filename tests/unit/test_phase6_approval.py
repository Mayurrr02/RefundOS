"""Unit tests for Phase 6 schemas and rejection validation."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from refundos_shared_schemas import (
    ApprovalRejectionRequest,
    RefundTimelineEventResponse,
    RefundTimelineResponse,
)

pytestmark = pytest.mark.unit


def test_approval_rejection_requires_non_empty_reason() -> None:
    with pytest.raises(ValidationError):
        ApprovalRejectionRequest(note="")
    with pytest.raises(ValidationError):
        ApprovalRejectionRequest(note="   ")
    with pytest.raises(ValidationError):
        ApprovalRejectionRequest(note="ab")

    valid = ApprovalRejectionRequest(note="  Outside return policy window  ")
    assert valid.note == "Outside return policy window"


def test_refund_timeline_schema_serialization() -> None:
    tl = RefundTimelineResponse(
        refund_request_id=uuid4(),
        current_status="approved",
        events=[
            RefundTimelineEventResponse(
                timestamp=datetime.now(UTC),
                event_type="refund_request.submitted",
                summary="Refund request submitted",
                details={"currency": "INR"},
            )
        ],
    )
    assert tl.current_status == "approved"
    assert len(tl.events) == 1
