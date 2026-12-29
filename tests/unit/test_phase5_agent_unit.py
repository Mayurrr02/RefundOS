"""Unit tests for Phase 5 LangGraph agent engine, LLM providers, and MCP client."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from refundos_agent import (
    AgentCallerContext,
    DeterministicMockLLMProvider,
    FastMCPToolClient,
    IntentType,
    LLMOutputError,
    LLMTimeoutError,
    MCPTimeoutError,
    OpenAICompatibleProvider,
    RedisCheckpointSaver,
    build_refund_agent_graph,
    new_trace_id,
    run_agent_workflow,
)

pytestmark = pytest.mark.unit


def _caller() -> AgentCallerContext:
    return AgentCallerContext(tenant_id=uuid4(), user_id=uuid4(), trace_id=new_trace_id())


async def test_intent_classification_and_conditional_routing() -> None:
    llm = DeterministicMockLLMProvider()
    assert (
        await llm.classify_intent(
            message="I want a refund for my damaged item", has_active_refund=False
        )
    ).intent == IntentType.REFUND_REQUEST
    assert (
        await llm.classify_intent(
            message="Why am I not eligible under policy?", has_active_refund=False
        )
    ).intent == IntentType.POLICY_EXPLANATION
    assert (
        await llm.classify_intent(message="Here is my photo evidence", has_active_refund=True)
    ).intent == IntentType.EVIDENCE_SUBMISSION
    assert (
        await llm.classify_intent(message="Where is my refund status?", has_active_refund=True)
    ).intent == IntentType.REFUND_STATUS
    assert (
        await llm.classify_intent(message="Hello, show my orders", has_active_refund=False)
    ).intent == IntentType.GENERAL_SUPPORT


async def test_graph_routes_policy_explanation_and_general_support() -> None:
    caller = _caller()
    mock_mcp = MagicMock(spec=FastMCPToolClient)
    mock_mcp.call_tool = AsyncMock(
        side_effect=lambda name, _payload: (
            {"outcome": "auto_approved", "reasons": ["Within threshold"]}
            if name == "check_refund_eligibility"
            else [{"id": str(uuid4())}]
        )
    )
    graph = build_refund_agent_graph(
        caller_ctx=caller,
        llm=DeterministicMockLLMProvider(),
        mcp_client=mock_mcp,
    )

    res_policy = await run_agent_workflow(
        graph=graph,
        caller_ctx=caller,
        thread_id="t-policy",
        input_state={
            "user_message": "Am I eligible under refund policy?",
            "order_id": str(uuid4()),
        },
    )
    assert res_policy["intent"] == IntentType.POLICY_EXPLANATION.value
    assert "policy_explanation_node" in res_policy["node_history"]

    res_general = await run_agent_workflow(
        graph=graph,
        caller_ctx=caller,
        thread_id="t-general",
        input_state={"user_message": "Show my recent orders"},
    )
    assert res_general["intent"] == IntentType.GENERAL_SUPPORT.value
    assert "general_support_node" in res_general["node_history"]


async def test_openai_provider_handles_timeout_and_malformed_output() -> None:
    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://api.example.com/v1",
            api_key="test-key",
            http_client=client,
        )
        with pytest.raises(LLMTimeoutError):
            await provider.classify_intent(message="refund", has_active_refund=False)

    def malformed_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"intent": "refund_request", "extra_hack": true}'}}
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(malformed_handler)) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://api.example.com/v1",
            api_key="test-key",
            http_client=client,
        )
        with pytest.raises(LLMOutputError):
            await provider.classify_intent(message="refund", has_active_refund=False)


async def test_graph_recovers_cleanly_on_llm_error() -> None:
    caller = _caller()
    failing_llm = MagicMock()
    failing_llm.classify_intent = AsyncMock(side_effect=LLMTimeoutError("LLM timed out"))
    mock_mcp = MagicMock(spec=FastMCPToolClient)

    graph = build_refund_agent_graph(
        caller_ctx=caller,
        llm=failing_llm,
        mcp_client=mock_mcp,
    )
    res = await run_agent_workflow(
        graph=graph,
        caller_ctx=caller,
        thread_id="t-err",
        input_state={"user_message": "I want a refund"},
    )
    assert "error_handler_node" in res["node_history"]
    assert "Unable to complete request" in res["response_message"]


async def test_mcp_client_retries_reads_only_and_enforces_timeout() -> None:
    calls = 0

    class _SlowClientCtx:
        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def call_tool(self, _name: str, _args: dict[str, Any]) -> Any:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.2)
            return None

    import refundos_agent.mcp_client as mcp_mod

    orig_client = mcp_mod.Client
    mcp_mod.Client = lambda _srv: _SlowClientCtx()  # type: ignore[assignment]
    try:
        client = FastMCPToolClient(MagicMock(), timeout_seconds=0.05, read_max_retries=2)
        with pytest.raises(MCPTimeoutError):
            await client.call_tool("list_orders", {"limit": 5})
        assert calls == 3  # 1 initial + 2 retries for idempotent read

        calls = 0
        with pytest.raises(MCPTimeoutError):
            await client.call_tool("create_refund_request", {"idempotency_key": "k1"})
        assert calls == 1  # never retry mutating tool
    finally:
        mcp_mod.Client = orig_client  # type: ignore[assignment]


async def test_redis_checkpointer_requires_tenant_id() -> None:
    saver = RedisCheckpointSaver(MagicMock())
    with pytest.raises(ValueError, match="tenant_id is required"):
        await saver.aget_tuple({"configurable": {"thread_id": "t1"}})
