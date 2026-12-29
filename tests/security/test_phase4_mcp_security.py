"""Security tests for Phase 4 MCP: cross-tenant isolation, RBAC, and secret safety."""

import json
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client
from fastmcp.exceptions import ToolError
from refundos_api.config import Settings
from refundos_api.main import create_app
from refundos_mcp import create_mcp_server

pytestmark = [pytest.mark.security, pytest.mark.integration]


def _live_settings() -> Settings:
    db_url = os.environ.get("DATABASE_URL")
    redis_url = os.environ.get("REDIS_URL")
    if not db_url or not redis_url:
        pytest.fail("DATABASE_URL and REDIS_URL must be set")
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url=db_url,
        redis_url=redis_url,
        auth_token_secret=os.environ.get(
            "AUTH_TOKEN_SECRET",
            "integration_test_secret_key_at_least_32_chars",
        ),  # type: ignore[arg-type]
    )


async def test_mcp_cross_tenant_and_customer_permission_boundaries() -> None:
    settings = _live_settings()
    app = create_app(settings)
    suffix = uuid4().hex[:8]
    owner_a_email = f"mcpsec-a-{suffix}@example.com"
    owner_b_email = f"mcpsec-b-{suffix}@example.com"
    cust1_email = f"mcpsec-c1-{suffix}@example.com"
    cust2_email = f"mcpsec-c2-{suffix}@example.com"
    slug_a = f"mcpsec-a-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as api_client:
        for email in (owner_a_email, owner_b_email, cust1_email, cust2_email):
            assert (
                api_client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "Sec"},
                ).status_code
                == 201
            )

        tok_a = api_client.post(
            "/api/v1/auth/login",
            json={"email": owner_a_email, "password": "Password123!"},
        ).json()["access_token"]
        tok_b = api_client.post(
            "/api/v1/auth/login",
            json={"email": owner_b_email, "password": "Password123!"},
        ).json()["access_token"]
        tok_c1 = api_client.post(
            "/api/v1/auth/login",
            json={"email": cust1_email, "password": "Password123!"},
        ).json()["access_token"]
        tok_c2 = api_client.post(
            "/api/v1/auth/login",
            json={"email": cust2_email, "password": "Password123!"},
        ).json()["access_token"]

        tid_a = api_client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"name": "MCP Sec A", "slug": slug_a},
        ).json()["tenant"]["id"]
        tid_b = api_client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"name": "MCP Sec B", "slug": f"mcpsec-b-{suffix}"},
        ).json()["tenant"]["id"]

        scoped_a = api_client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"tenant_id": tid_a},
        ).json()["access_token"]
        scoped_b = api_client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"tenant_id": tid_b},
        ).json()["access_token"]

        prod_id = api_client.post(
            "/api/v1/products",
            headers={"Authorization": f"Bearer {scoped_a}"},
            json={
                "name": "Item",
                "slug": f"item-{suffix}",
                "price_minor": 10_000,
                "stock_quantity": 5,
            },
        ).json()["id"]

        # Customer 1 creates an order in Tenant A
        assert (
            api_client.post(
                f"/api/v1/storefront/{slug_a}/cart/items",
                headers={"Authorization": f"Bearer {tok_c1}"},
                json={"product_id": prod_id, "quantity": 1},
            ).status_code
            == 200
        )
        order_id = api_client.post(
            f"/api/v1/storefront/{slug_a}/checkout",
            headers={"Authorization": f"Bearer {tok_c1}"},
            json={"idempotency_key": f"mcpsec-chk-{suffix}"},
        ).json()["order"]["id"]
        # Ensure Customer 2 has a customer profile in Tenant A
        assert (
            api_client.get(
                f"/api/v1/storefront/{slug_a}/cart",
                headers={"Authorization": f"Bearer {tok_c2}"},
            ).status_code
            == 200
        )

    active_headers: dict[str, str] = {}
    mcp = create_mcp_server(settings, auth_header_provider=lambda: active_headers)

    async with Client(mcp) as mcp_client:
        # 1. Tenant B owner cannot see Tenant A's order via MCP
        active_headers.update({"Authorization": f"Bearer {scoped_b}"})
        with pytest.raises(ToolError):
            await mcp_client.call_tool("get_order_details", {"payload": {"order_id": order_id}})

        # 2. Customer 2 cannot see Customer 1's order in Tenant A
        active_headers.clear()
        active_headers.update({"Authorization": f"Bearer {tok_c2}", "X-Tenant-Slug": slug_a})
        with pytest.raises(ToolError):
            await mcp_client.call_tool("get_order_details", {"payload": {"order_id": order_id}})

        # 3. Customer cannot call staff-only approval queue tools
        with pytest.raises(ToolError):
            await mcp_client.call_tool("list_pending_approvals", {"payload": {}})
        with pytest.raises(ToolError):
            await mcp_client.call_tool("get_reviewer_availability", {"payload": {}})

        # 4. Customer 1's order response never contains secrets or authorization fields
        active_headers.update({"Authorization": f"Bearer {tok_c1}", "X-Tenant-Slug": slug_a})
        res = await mcp_client.call_tool("get_order_details", {"payload": {"order_id": order_id}})
        raw = json.dumps(getattr(res, "data", None) or res.content[0].text)
        assert "password_hash" not in raw
        assert "authorization_id" not in raw
