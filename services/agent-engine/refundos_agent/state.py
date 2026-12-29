"""Typed LangGraph workflow state and trusted server-side caller contract."""

from dataclasses import dataclass
from typing import Any, TypedDict
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AgentCallerContext:
    """Trusted server-side identity bound to a LangGraph workflow invocation."""

    tenant_id: UUID
    user_id: UUID
    trace_id: str


class AgentWorkflowState(TypedDict, total=False):
    """Typed state passed through the RefundOS LangGraph workflow."""

    trace_id: str
    tenant_id: str
    user_id: str
    thread_id: str
    user_message: str
    order_id: str | None
    refund_request_id: str | None
    requested_amount_minor: int | None
    currency: str
    idempotency_key: str | None
    evidence: dict[str, Any]
    intent: str
    eligibility: dict[str, Any] | None
    refund_request: dict[str, Any] | None
    timeline: dict[str, Any] | None
    response_message: str
    requires_user_input: bool
    prompt_injection_detected: bool
    error: str | None
    node_history: list[str]
