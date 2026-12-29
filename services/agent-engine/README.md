# RefundOS Agent Engine (`services/agent-engine`)

> **Phase 0 Status:** Documented placeholder only. No LangGraph workflow or agent code is implemented yet.

## Purpose

The `agent-engine` service will host the LangGraph multi-agent workflow orchestration introduced in **Phase 5** (see [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md#8-multi-agent-workflow)):

- Intent classification
- Order & payment fact retrieval (via authenticated MCP tools)
- Fraud/risk signal assessment
- Policy explanation (final authorization remains deterministic in the FastAPI/policy-engine layer)
- Escalation & human-in-the-loop ticket pauses with durable checkpoints

## Planned Boundaries

- **Orchestrator:** LangGraph with durable, tenant-scoped workflow checkpoints.
- **Tool Access:** Calls `services/mcp-server` over an authenticated boundary; never accesses the database or payment provider directly.
- **Authorization:** Never authorizes financial operations directly; deterministic backend policy and authorization records remain the source of truth.
