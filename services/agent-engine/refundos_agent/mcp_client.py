"""Authenticated FastMCP tool client with timeouts and bounded read retries."""

import asyncio
import json
from typing import Any

from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

_IDEMPOTENT_READ_TOOLS = frozenset(
    {
        "list_orders",
        "get_order_details",
        "check_refund_eligibility",
        "get_refund_request_status",
        "get_return_request",
        "list_pending_approvals",
        "get_approval_case_details",
        "get_reviewer_availability",
        "get_refund_timeline",
    }
)


class MCPClientError(Exception):
    """Base error for MCP tool invocations."""


class MCPTimeoutError(MCPClientError):
    """Raised when an MCP tool call exceeds the configured timeout."""


class MCPToolCallError(MCPClientError):
    """Raised when an MCP tool returns an error or rejects input."""


class FastMCPToolClient:
    """Async client calling RefundOS FastMCP tools with timeout & bounded retries."""

    def __init__(
        self,
        mcp_server: FastMCP,
        *,
        timeout_seconds: float = 10.0,
        read_max_retries: int = 2,
    ) -> None:
        self._mcp_server = mcp_server
        self._timeout_seconds = timeout_seconds
        self._read_max_retries = read_max_retries

    async def call_tool(self, tool_name: str, payload: dict[str, Any]) -> Any:
        """Invoke an MCP tool with asyncio timeout and retries for read-only tools."""
        is_read_only = tool_name in _IDEMPOTENT_READ_TOOLS
        max_attempts = (1 + self._read_max_retries) if is_read_only else 1

        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                async with Client(self._mcp_server) as client:
                    result = await asyncio.wait_for(
                        client.call_tool(tool_name, {"payload": payload}),
                        timeout=self._timeout_seconds,
                    )
                data = getattr(result, "data", None)
                if data is not None:
                    return data
                content = getattr(result, "content", [])
                if content:
                    return json.loads(content[0].text)
                return None
            except TimeoutError as exc:
                last_exc = MCPTimeoutError(f"MCP tool '{tool_name}' timed out")
                if attempt >= max_attempts:
                    raise last_exc from exc
            except ToolError as exc:
                # Tool/auth/validation errors are deterministic; do not retry
                raise MCPToolCallError(str(exc)) from exc
            except Exception as exc:
                last_exc = MCPToolCallError(f"MCP tool '{tool_name}' failed: {exc}")
                if attempt >= max_attempts:
                    raise last_exc from exc

        assert last_exc is not None
        raise last_exc
