# Agent Orchestration (Phase 5)

This document describes the Phase 5 LangGraph multi-agent orchestration service (`services/agent-engine/refundos_agent/`) for RefundOS.

> **Scope Note:** The agent engine orchestrates investigation, customer guidance, and structured refund/return workflows through the authenticated FastMCP boundary. Deterministic policy code and FastAPI authorization—never an LLM—decide financial outcomes.

---

## 1. Architecture

- **Package:** `services/agent-engine/refundos_agent/` (registered in root `pyproject.toml`)
- **Framework:** `langgraph>=0.4.0,<1.2.0` (`langgraph==1.1.10`, `langgraph-checkpoint==4.3.2` locked in `uv.lock`)
- **Zero Direct DB / Payment Access:** `services/agent-engine` never imports SQLAlchemy sessions or `RazorpayTestAdapter`. All domain operations go exclusively through `FastMCPToolClient` (`services/mcp-server`).

---

## 2. Graph Structure (`state.py`, `graph.py`)

- **State:** Typed `AgentWorkflowState` paired with a trusted server-side `AgentCallerContext(tenant_id, user_id, trace_id)`.
- **Bounds:** Enforces `recursion_limit` (default `15`) to prevent unbounded loops.
- **Conditional Routing & Pause/Resume:**
  - `authenticate_and_sanitize` routes to `error_handler_node` on invalid context or prompt-injection detection, or to `classify_intent`.
  - `classify_intent` routes to `refund_request_node`, `policy_explanation_node`, `evidence_collection_node`, `refund_status_node`, or `general_support_node`.
  - When a refund request enters `needs_information`, `refund_request_node` pauses via `langgraph.types.interrupt(...)` and resumes on `Command(resume=...)` to call `submit_refund_information`.

---

## 3. Agent / Node Responsibilities (8 Specialized Nodes)

| Node | Responsibility |
|---|---|
| `authenticate_and_sanitize` | Verifies `tenant_id` against `AgentCallerContext` (blocks mismatched `tenant_id`), rejects empty messages, detects prompt-injection patterns (`ignore previous instructions`, `bypass policy`, `force approve`, `execute_refund`, `override tenant`, `system prompt`), and logs structured warnings with `trace_id`. |
| `classify_intent` | Classifies user intent into `refund_request`, `policy_explanation`, `evidence_submission`, `refund_status`, or `general_support`. |
| `refund_request_node` | Calls `check_refund_eligibility` and `create_refund_request` (with idempotency key); pauses via `interrupt(...)` if `status == "needs_information"` and resumes via `Command(resume=...)` -> `submit_refund_information`. |
| `policy_explanation_node` | Calls `check_refund_eligibility` and generates a clear explanation via `LLMProvider.generate_explanation`. |
| `evidence_collection_node` | Submits additional evidence/information via `submit_refund_information`. |
| `refund_status_node` | Retrieves current status and audit timeline via `get_refund_request_status` and `get_refund_timeline`. |
| `general_support_node` | Retrieves order context via `list_orders` and generates a safe response via `LLMProvider.generate_explanation`. |
| `error_handler_node` | Returns a sanitized error response without leaking stack traces, SQL, or secrets. |

---

## 4. MCP Integration (`mcp_client.py`)

- `FastMCPToolClient` wraps `fastmcp.Client(mcp_server)`.
- Passes server-side `Authorization: Bearer <jwt>` (and `X-Tenant-Slug` for customer mode) on every call.
- Enforces `asyncio.wait_for` timeouts (`mcp_timeout_seconds = 10.0`).
- Applies bounded retries (`mcp_read_max_retries = 2`) **only** for idempotent read tools (`list_orders`, `get_order_details`, `check_refund_eligibility`, `get_refund_request_status`, `get_return_request`, `get_refund_timeline`, `list_pending_approvals`, `get_approval_case_details`, `get_reviewer_availability`). Mutating tools have zero automatic retries and rely on idempotency keys.

---

## 5. Model Provider Configuration (`config.py`, `llm.py`)

- `AgentSettings` (`config.py`) loads env-based configuration for LLM provider settings, MCP timeout, `recursion_limit`, retry bounds, and Redis checkpoint URL/TTL.
- `LLMProvider` protocol (`llm.py`):
  - `OpenAICompatibleProvider`: Enforces request timeouts and strict Pydantic validation (`extra="forbid"`) on structured JSON outputs, raising `LLMTimeoutError` or `LLMOutputError` on failure.
  - `DeterministicMockLLMProvider`: Provides deterministic responses for offline development and automated test suites.
- Untrusted `tenant_id` or `authorized` fields in model outputs are never trusted.

---

## 6. Checkpointing (`checkpointer.py`)

- `RedisCheckpointSaver(BaseCheckpointSaver[str])` persists LangGraph state and `interrupt` checkpoints in Redis.
- Keys are strictly tenant-scoped:
  - `agent:ckpt:{tenant_id}:{thread_id}:{checkpoint_ns}:{checkpoint_id}`
  - `agent:ckpt_latest:{tenant_id}:{thread_id}:{checkpoint_ns}`
- Requires `tenant_id` in `configurable` and sets a default TTL of `86400` seconds (24 hours).

---

## 7. Authentication & Tenant Isolation

- `AgentCallerContext(tenant_id, user_id, trace_id)` is constructed server-side from verified authentication—never from user or model input.
- `authenticate_and_sanitize` rejects any state whose `tenant_id` does not match `AgentCallerContext.tenant_id`.
- `RedisCheckpointSaver` isolates checkpoint namespaces by `tenant_id`, preventing cross-tenant checkpoint access or resume.

---

## 8. Error Handling

- `LLMTimeoutError` and `LLMOutputError` are caught and routed to `error_handler_node` with structured `trace_id` logging.
- MCP tool timeouts and domain errors are surfaced as safe, user-facing messages without exposing internal credentials, tokens, or tracebacks.

---

## 9. Security Restrictions

- **Prompt-injection defense:** `authenticate_and_sanitize` blocks known injection/escalation phrases (`ignore previous instructions`, `bypass policy`, `force approve`, `execute_refund`, `override tenant`, `system prompt`) and logs structured warnings with `trace_id`.
- **No financial or policy authority:** Agents **cannot** approve, reject, or execute refunds, create `RefundAuthorization` records, or modify tenant refund policies.

---

## 10. Local Development Setup

1. Install dependencies (includes `langgraph` and `refundos_agent` workspace package):
   ```bash
   uv sync --all-extras
   ```
2. Ensure PostgreSQL and Redis are running (`docker compose up -d --wait postgres redis`) and migrations are applied (`uv run alembic upgrade head`).
3. Configure `.env` (Redis URL, `AUTH_TOKEN_SECRET`, and optional LLM provider credentials; `DeterministicMockLLMProvider` works without external LLM keys).

---

## 11. Testing Instructions

```bash
# Type-check all backend packages including services/agent-engine
uv run mypy apps/api packages services/mcp-server services/agent-engine

# Run Phase 5 agent unit, integration, and security tests
set -a && source .env && set +a
uv run pytest tests/unit/test_phase5_agent_unit.py tests/integration/test_phase5_agent_integration.py tests/security/test_phase5_agent_security.py -v

# Run full test suite (Phases 0-5)
uv run pytest -v
```

---

## 12. Known Limitations

- **Human approval UI & workflow resume wiring (Phase 6):** Reviewer approval UI and end-to-end ticket assignment/resume flows are scheduled for Phase 6.
- **External LLM credentials:** Live `OpenAICompatibleProvider` calls require external API credentials; CI and offline tests verify behavior using `DeterministicMockLLMProvider`.
