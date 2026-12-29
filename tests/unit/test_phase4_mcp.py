"""Unit tests for Phase 4 FastMCP server, tool discovery, and strict input schemas."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from refundos_api.config import Settings
from refundos_mcp import create_mcp_server
from refundos_mcp.schemas import (
    CheckRefundEligibilityInput,
    CreateRefundRequestInput,
    ListOrdersInput,
    OrderIdInput,
)

pytestmark = pytest.mark.unit


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test_db",
        redis_url="redis://localhost:6379/0",
        auth_token_secret="unit_test_secret_key_at_least_32_chars",  # type: ignore[arg-type]
    )


def test_input_schemas_forbid_extra_tenant_and_auth_fields() -> None:
    with pytest.raises(ValidationError):
        ListOrdersInput.model_validate({"limit": 10, "tenant_id": str(uuid4())})

    with pytest.raises(ValidationError):
        OrderIdInput.model_validate({"order_id": str(uuid4()), "authorized": True})

    with pytest.raises(ValidationError):
        CheckRefundEligibilityInput.model_validate(
            {"order_id": str(uuid4()), "customer_id": str(uuid4())}
        )

    with pytest.raises(ValidationError):
        CreateRefundRequestInput.model_validate(
            {
                "order_id": str(uuid4()),
                "reason": "Broken",
                "idempotency_key": "idem-12345678",
                "tenant_id": str(uuid4()),
            }
        )


async def test_mcp_server_tool_discovery_and_no_privileged_write_tools() -> None:
    mcp = create_mcp_server(
        _test_settings(),
        session_factory=MagicMock(),
        redis_client=MagicMock(),
    )
    expected_tools = {
        "list_orders",
        "get_order_details",
        "check_refund_eligibility",
        "create_refund_request",
        "get_refund_request_status",
        "create_return_request",
        "get_return_request",
        "submit_refund_information",
        "list_pending_approvals",
        "get_approval_case_details",
        "get_reviewer_availability",
        "get_refund_timeline",
    }
    async with Client(mcp) as client:
        tools = await client.list_tools()
        tool_names = {t.name for t in tools}
        assert expected_tools.issubset(tool_names)
        assert "approve_refund" not in tool_names
        assert "reject_refund" not in tool_names
        assert "execute_refund" not in tool_names


async def test_mcp_rejects_missing_auth_and_extra_input_fields() -> None:
    mcp = create_mcp_server(
        _test_settings(),
        auth_header_provider=lambda: {},
        session_factory=MagicMock(),
        redis_client=MagicMock(),
    )
    async with Client(mcp) as client:
        with pytest.raises(ToolError):
            await client.call_tool(
                "list_orders",
                {"payload": {"limit": 5, "tenant_id": str(uuid4())}},
            )
