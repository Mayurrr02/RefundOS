# RefundOS MCP Server (`services/mcp-server`)

> **Phase 0 Status:** Documented placeholder only. No FastMCP server or tools are implemented yet.

## Purpose

The `mcp-server` service will expose narrowly scoped, authenticated, tenant-isolated tools to the agent engine using **FastMCP**, scheduled for **Phase 4** (see [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md#10-mcp-server-design)).

## Planned Security Contract

- Authenticate every MCP caller/service.
- Derive tenant context from trusted server-side identity, never arbitrary model arguments.
- Delegate to shared domain services or authenticated internal FastAPI APIs (no duplicated business logic or direct table mutations bypassing authorization).
- Never expose payment secrets or unrestricted database access to agents.
- Require durable, one-time backend authorization records for `execute_refund`.
