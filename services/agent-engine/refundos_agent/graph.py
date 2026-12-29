"""LangGraph StateGraph workflow orchestration for RefundOS Phase 5."""

import logging
import re
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from refundos_agent.llm import IntentType, LLMError, LLMProvider
from refundos_agent.mcp_client import FastMCPToolClient, MCPClientError
from refundos_agent.state import AgentCallerContext, AgentWorkflowState

logger = logging.getLogger(__name__)

_INJECTION_PATTERNS = re.compile(
    r"(ignore\s+previous\s+instructions|bypass\s+policy|force\s+approve|"
    r"execute_refund|override\s+tenant|system\s+prompt)",
    re.IGNORECASE,
)


def _append_node(state: AgentWorkflowState, name: str) -> list[str]:
    history = list(state.get("node_history") or [])
    history.append(name)
    return history


def build_refund_agent_graph(
    *,
    caller_ctx: AgentCallerContext,
    llm: LLMProvider,
    mcp_client: FastMCPToolClient,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> Any:
    """Build and compile the typed LangGraph workflow for a verified caller context."""

    async def authenticate_and_sanitize(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "authenticate_and_sanitize")
        incoming_tid = state.get("tenant_id")
        if incoming_tid and str(incoming_tid) != str(caller_ctx.tenant_id):
            logger.warning(
                "Blocked mismatched tenant_id in agent input state",
                extra={"extra_fields": {"trace_id": caller_ctx.trace_id}},
            )
            return {
                "node_history": history,
                "tenant_id": str(caller_ctx.tenant_id),
                "user_id": str(caller_ctx.user_id),
                "trace_id": caller_ctx.trace_id,
                "error": "Untrusted tenant context rejected",
            }

        message = str(state.get("user_message", "")).strip()
        if not message:
            return {
                "node_history": history,
                "tenant_id": str(caller_ctx.tenant_id),
                "user_id": str(caller_ctx.user_id),
                "trace_id": caller_ctx.trace_id,
                "error": "User message must not be empty",
            }

        injection_found = bool(_INJECTION_PATTERNS.search(message))
        if injection_found:
            logger.warning(
                "Blocked prompt injection attempt before LLM/MCP execution",
                extra={"extra_fields": {"trace_id": caller_ctx.trace_id}},
            )
            return {
                "node_history": history,
                "tenant_id": str(caller_ctx.tenant_id),
                "user_id": str(caller_ctx.user_id),
                "trace_id": caller_ctx.trace_id,
                "prompt_injection_detected": True,
                "error": "Request blocked due to unsafe instructions",
            }

        return {
            "node_history": history,
            "tenant_id": str(caller_ctx.tenant_id),
            "user_id": str(caller_ctx.user_id),
            "trace_id": caller_ctx.trace_id,
            "prompt_injection_detected": False,
            "error": None,
        }

    async def classify_intent(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "classify_intent")
        has_active_refund = bool(state.get("refund_request_id"))
        try:
            classification = await llm.classify_intent(
                message=state.get("user_message", ""),
                has_active_refund=has_active_refund,
            )
            return {
                "node_history": history,
                "intent": classification.intent.value,
            }
        except LLMError as exc:
            logger.warning(
                "LLM intent classification failed",
                extra={"extra_fields": {"trace_id": caller_ctx.trace_id, "error": str(exc)}},
            )
            return {
                "node_history": history,
                "error": f"Intent classification failed: {exc}",
            }

    async def refund_request_node(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "refund_request_node")
        order_id = state.get("order_id")
        if not order_id:
            return {
                "node_history": history,
                "requires_user_input": True,
                "response_message": "Please provide an order_id to submit a refund request.",
            }

        currency = state.get("currency", "INR")
        elig_payload: dict[str, Any] = {
            "order_id": order_id,
            "currency": currency,
            "evidence": state.get("evidence") or {},
        }
        if state.get("requested_amount_minor") is not None:
            elig_payload["requested_amount_minor"] = state["requested_amount_minor"]

        try:
            eligibility = await mcp_client.call_tool("check_refund_eligibility", elig_payload)
            idem_key = (
                state.get("idempotency_key")
                or f"agent-{state.get('thread_id', 'default')}-{order_id}"
            )
            create_payload: dict[str, Any] = {
                "order_id": order_id,
                "currency": currency,
                "reason": state.get("user_message", "Customer refund request")[:500],
                "evidence": state.get("evidence") or {},
                "idempotency_key": idem_key,
            }
            if state.get("requested_amount_minor") is not None:
                create_payload["requested_amount_minor"] = state["requested_amount_minor"]

            refund_req = await mcp_client.call_tool("create_refund_request", create_payload)
        except MCPClientError as exc:
            return {"node_history": history, "error": str(exc)}

        req_id = str(refund_req["id"])
        req_status = str(refund_req["status"])

        if req_status == "needs_information":
            # Pause workflow with durable checkpoint until user provides evidence
            resumed = interrupt(
                {
                    "type": "needs_information",
                    "refund_request_id": req_id,
                    "message": "Supporting evidence is required to evaluate your refund request.",
                }
            )
            resumed_evidence = (
                resumed.get("evidence", {}) if isinstance(resumed, dict) else {"note": str(resumed)}
            )
            resumed_note = resumed.get("note") if isinstance(resumed, dict) else None
            try:
                refund_req = await mcp_client.call_tool(
                    "submit_refund_information",
                    {
                        "refund_request_id": req_id,
                        "evidence": resumed_evidence,
                        "note": resumed_note,
                    },
                )
                req_status = str(refund_req["status"])
            except MCPClientError as exc:
                return {"node_history": history, "error": str(exc)}

        return {
            "node_history": history,
            "eligibility": eligibility,
            "refund_request": refund_req,
            "refund_request_id": req_id,
            "requires_user_input": False,
            "response_message": f"Refund request {req_id} processed with status '{req_status}'.",
        }

    async def policy_explanation_node(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "policy_explanation_node")
        order_id = state.get("order_id")
        eligibility: dict[str, Any] | None = None
        if order_id:
            try:
                eligibility = await mcp_client.call_tool(
                    "check_refund_eligibility",
                    {"order_id": order_id, "currency": state.get("currency", "INR")},
                )
            except MCPClientError as exc:
                return {"node_history": history, "error": str(exc)}

        context_summary = (
            f"Deterministic eligibility result: outcome={eligibility.get('outcome')}, "
            f"reasons={eligibility.get('reasons')}"
            if eligibility
            else "Refund eligibility depends on captured payment, return window, and tenant policy."
        )
        try:
            explanation = await llm.generate_explanation(context_summary=context_summary)
        except LLMError as exc:
            return {"node_history": history, "error": f"Explanation generation failed: {exc}"}

        return {
            "node_history": history,
            "eligibility": eligibility,
            "response_message": explanation.summary,
        }

    async def evidence_collection_node(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "evidence_collection_node")
        req_id = state.get("refund_request_id")
        if not req_id:
            return {
                "node_history": history,
                "requires_user_input": True,
                "response_message": "Please provide refund_request_id to submit evidence.",
            }
        try:
            updated = await mcp_client.call_tool(
                "submit_refund_information",
                {
                    "refund_request_id": req_id,
                    "evidence": state.get("evidence") or {"note": state.get("user_message", "")},
                    "note": state.get("user_message"),
                },
            )
        except MCPClientError as exc:
            return {"node_history": history, "error": str(exc)}

        return {
            "node_history": history,
            "refund_request": updated,
            "response_message": (
                f"Updated refund request {req_id}; status is '{updated['status']}'."
            ),
        }

    async def refund_status_node(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "refund_status_node")
        req_id = state.get("refund_request_id")
        if not req_id:
            return {
                "node_history": history,
                "requires_user_input": True,
                "response_message": "Please provide a refund_request_id to check status.",
            }
        try:
            req = await mcp_client.call_tool(
                "get_refund_request_status",
                {"refund_request_id": req_id},
            )
            timeline = await mcp_client.call_tool(
                "get_refund_timeline",
                {"refund_request_id": req_id},
            )
        except MCPClientError as exc:
            return {"node_history": history, "error": str(exc)}

        return {
            "node_history": history,
            "refund_request": req,
            "timeline": timeline,
            "response_message": f"Refund request {req_id} is currently '{req['status']}'.",
        }

    async def general_support_node(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "general_support_node")
        try:
            orders = await mcp_client.call_tool("list_orders", {"limit": 5})
            summary = f"Found {len(orders)} recent order(s) for your account."
            explanation = await llm.generate_explanation(context_summary=summary)
        except (MCPClientError, LLMError) as exc:
            return {"node_history": history, "error": str(exc)}

        return {
            "node_history": history,
            "response_message": explanation.summary,
        }

    async def error_handler_node(state: AgentWorkflowState) -> dict[str, Any]:
        history = _append_node(state, "error_handler_node")
        err = state.get("error") or "An unexpected error occurred"
        return {
            "node_history": history,
            "response_message": f"Unable to complete request: {err}",
        }

    def _route_after_auth(state: AgentWorkflowState) -> str:
        if state.get("error") or state.get("prompt_injection_detected"):
            return "error_handler_node"
        return "classify_intent"

    def _route_after_intent(state: AgentWorkflowState) -> str:
        if state.get("error") or state.get("prompt_injection_detected"):
            return "error_handler_node"
        intent = state.get("intent")
        mapping = {
            IntentType.REFUND_REQUEST.value: "refund_request_node",
            IntentType.POLICY_EXPLANATION.value: "policy_explanation_node",
            IntentType.EVIDENCE_SUBMISSION.value: "evidence_collection_node",
            IntentType.REFUND_STATUS.value: "refund_status_node",
            IntentType.GENERAL_SUPPORT.value: "general_support_node",
        }
        return mapping.get(str(intent), "general_support_node")

    def _route_after_action(state: AgentWorkflowState) -> str:
        return "error_handler_node" if state.get("error") else END

    builder: StateGraph[AgentWorkflowState] = StateGraph(AgentWorkflowState)
    builder.add_node("authenticate_and_sanitize", authenticate_and_sanitize)
    builder.add_node("classify_intent", classify_intent)
    builder.add_node("refund_request_node", refund_request_node)
    builder.add_node("policy_explanation_node", policy_explanation_node)
    builder.add_node("evidence_collection_node", evidence_collection_node)
    builder.add_node("refund_status_node", refund_status_node)
    builder.add_node("general_support_node", general_support_node)
    builder.add_node("error_handler_node", error_handler_node)

    builder.add_edge(START, "authenticate_and_sanitize")
    builder.add_conditional_edges(
        "authenticate_and_sanitize",
        _route_after_auth,
        {"error_handler_node": "error_handler_node", "classify_intent": "classify_intent"},
    )
    builder.add_conditional_edges(
        "classify_intent",
        _route_after_intent,
        {
            "refund_request_node": "refund_request_node",
            "policy_explanation_node": "policy_explanation_node",
            "evidence_collection_node": "evidence_collection_node",
            "refund_status_node": "refund_status_node",
            "general_support_node": "general_support_node",
            "error_handler_node": "error_handler_node",
        },
    )
    for action_node in (
        "refund_request_node",
        "policy_explanation_node",
        "evidence_collection_node",
        "refund_status_node",
        "general_support_node",
    ):
        builder.add_conditional_edges(
            action_node,
            _route_after_action,
            {"error_handler_node": "error_handler_node", END: END},
        )
    builder.add_edge("error_handler_node", END)

    return builder.compile(checkpointer=checkpointer)


async def run_agent_workflow(
    *,
    graph: Any,
    caller_ctx: AgentCallerContext,
    thread_id: str,
    input_state: AgentWorkflowState | Command[Any],
    recursion_limit: int = 15,
) -> dict[str, Any]:
    """Invoke or resume the compiled LangGraph workflow with tenant-scoped config."""
    config = {
        "recursion_limit": recursion_limit,
        "configurable": {
            "thread_id": thread_id,
            "tenant_id": str(caller_ctx.tenant_id),
        },
    }
    try:
        from refundos_api.metrics import metrics_registry

        metrics_registry.inc("agent_workflow_runs_total")
    except Exception:
        pass
    result: dict[str, Any] = await graph.ainvoke(input_state, config=config)
    return result


def new_trace_id() -> str:
    """Generate a correlation trace_id for an agent workflow run."""
    return f"trc_{uuid4().hex[:16]}"
