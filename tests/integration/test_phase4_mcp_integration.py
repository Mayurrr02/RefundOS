"""Live PostgreSQL (refundos_app NOBYPASSRLS) & Redis integration tests for Phase 4 MCP."""

import hashlib
import hmac
import json
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client
from fastmcp.exceptions import ToolError
from refundos_api.config import Settings
from refundos_api.dependencies import get_payment_adapter
from refundos_api.main import create_app
from refundos_api.payments import (
    PaymentOrderResult,
    PaymentStatusResult,
    RefundOrderResult,
    RefundStatusResult,
)
from refundos_database import PaymentAttemptStatus, RefundExecutionStatus
from refundos_mcp import create_mcp_server

pytestmark = pytest.mark.integration


class _MCPTestAdapter:
    provider_name = "razorpay"

    def __init__(self, webhook_secret: str) -> None:
        self.webhook_secret = webhook_secret

    async def create_order(
        self,
        *,
        amount_minor: int,
        currency: str,
        receipt: str,
        idempotency_key: str,
    ) -> PaymentOrderResult:
        _ = receipt, idempotency_key
        return PaymentOrderResult(
            provider="razorpay",
            provider_order_id=f"order_rzp_{uuid4().hex[:10]}",
            status=PaymentAttemptStatus.PENDING,
            amount_minor=amount_minor,
            currency=currency,
        )

    async def fetch_payment_status(self, *, provider_payment_id: str) -> PaymentStatusResult:
        return PaymentStatusResult(
            provider="razorpay",
            provider_payment_id=provider_payment_id,
            provider_order_id=None,
            status=PaymentAttemptStatus.CAPTURED,
        )

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        expected = hmac.new(
            self.webhook_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    async def create_refund(
        self,
        *,
        provider_payment_id: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        notes: dict[str, str] | None = None,
    ) -> RefundOrderResult:
        _ = provider_payment_id, idempotency_key, notes
        return RefundOrderResult(
            provider="razorpay",
            provider_refund_id=f"rfnd_{uuid4().hex[:10]}",
            status=RefundExecutionStatus.SUCCEEDED,
            amount_minor=amount_minor,
            currency=currency,
        )

    async def fetch_refund_status(
        self,
        *,
        provider_refund_id: str,
        provider_payment_id: str | None = None,
    ) -> RefundStatusResult:
        _ = provider_payment_id
        return RefundStatusResult(
            provider="razorpay",
            provider_refund_id=provider_refund_id,
            status=RefundExecutionStatus.SUCCEEDED,
        )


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


def _parse_tool_data(result: object) -> object:
    data = getattr(result, "data", None)
    if data is not None:
        return data
    content = getattr(result, "content", [])
    if content:
        return json.loads(content[0].text)
    return None


async def test_mcp_end_to_end_customer_and_reviewer_tools() -> None:
    webhook_secret = "whsec_phase4_mcp"
    adapter = _MCPTestAdapter(webhook_secret=webhook_secret)
    settings = _live_settings()
    app = create_app(settings)
    app.dependency_overrides[get_payment_adapter] = lambda: adapter

    suffix = uuid4().hex[:8]
    owner_email = f"mcp-owner-{suffix}@example.com"
    rev_email = f"mcp-rev-{suffix}@example.com"
    cust_email = f"mcp-cust-{suffix}@example.com"
    tenant_slug = f"mcp-shop-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as api_client:
        for email in (owner_email, rev_email, cust_email):
            assert (
                api_client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "MCP User"},
                ).status_code
                == 201
            )
        owner_tok = api_client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "Password123!"},
        ).json()["access_token"]
        rev_tok = api_client.post(
            "/api/v1/auth/login",
            json={"email": rev_email, "password": "Password123!"},
        ).json()["access_token"]
        cust_tok = api_client.post(
            "/api/v1/auth/login",
            json={"email": cust_email, "password": "Password123!"},
        ).json()["access_token"]

        tenant_id = api_client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"name": "MCP Shop", "slug": tenant_slug},
        ).json()["tenant"]["id"]
        owner_scoped = api_client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]
        owner_h = {"Authorization": f"Bearer {owner_scoped}"}

        assert (
            api_client.post(
                "/api/v1/tenants/current/members",
                headers=owner_h,
                json={"email": rev_email, "role": "refund_reviewer"},
            ).status_code
            == 201
        )
        rev_scoped = api_client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {rev_tok}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]

        # Require evidence above 100000 and threshold 500000
        assert (
            api_client.put(
                "/api/v1/refund-policies",
                headers=owner_h,
                json={
                    "auto_refund_threshold_minor": 500_000,
                    "return_window_days": 30,
                    "require_evidence_above_minor": 100_000,
                },
            ).status_code
            == 200
        )

        prod_id = api_client.post(
            "/api/v1/products",
            headers=owner_h,
            json={
                "name": "Headphones",
                "slug": f"hp-{suffix}",
                "price_minor": 600_000,
                "stock_quantity": 5,
            },
        ).json()["id"]

        cust_h = {"Authorization": f"Bearer {cust_tok}"}
        assert (
            api_client.post(
                f"/api/v1/storefront/{tenant_slug}/cart/items",
                headers=cust_h,
                json={"product_id": prod_id, "quantity": 1},
            ).status_code
            == 200
        )
        chk = api_client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_h,
            json={"idempotency_key": f"mcp-chk-{suffix}"},
        ).json()
        order_id = chk["order"]["id"]
        order_item_id = chk["order"]["items"][0]["id"]

        wh_payload = json.dumps(
            {
                "event": "payment.captured",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": f"pay_mcp_{suffix}",
                            "order_id": chk["payment"]["provider_order_id"],
                            "status": "captured",
                            "amount": chk["order"]["total_minor"],
                            "currency": "INR",
                        }
                    }
                },
            }
        ).encode("utf-8")
        wh_sig = hmac.new(webhook_secret.encode("utf-8"), wh_payload, hashlib.sha256).hexdigest()
        assert (
            api_client.post(
                "/api/v1/webhooks/payments/razorpay",
                content=wh_payload,
                headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": f"evt-{suffix}"},
            ).status_code
            == 200
        )

    active_headers: dict[str, str] = {
        "Authorization": f"Bearer {cust_tok}",
        "X-Tenant-Slug": tenant_slug,
    }
    mcp = create_mcp_server(
        settings,
        auth_header_provider=lambda: active_headers,
        payment_adapter=adapter,
    )

    async with Client(mcp) as mcp_client:
        # 1. Customer lists & gets order
        orders = _parse_tool_data(
            await mcp_client.call_tool("list_orders", {"payload": {"limit": 10}})
        )
        assert isinstance(orders, list) and len(orders) == 1
        order_detail = _parse_tool_data(
            await mcp_client.call_tool("get_order_details", {"payload": {"order_id": order_id}})
        )
        assert isinstance(order_detail, dict) and order_detail["id"] == order_id

        # 2. Read-only eligibility check
        elig = _parse_tool_data(
            await mcp_client.call_tool(
                "check_refund_eligibility",
                {"payload": {"order_id": order_id, "currency": "INR"}},
            )
        )
        assert isinstance(elig, dict)
        assert elig["eligible"] is True
        assert elig["outcome"] == "needs_information"

        # 3. Create & get return request
        ret = _parse_tool_data(
            await mcp_client.call_tool(
                "create_return_request",
                {
                    "payload": {
                        "order_id": order_id,
                        "reason": "Damaged box",
                        "items": [{"order_item_id": order_item_id, "quantity": 1}],
                    }
                },
            )
        )
        assert isinstance(ret, dict)
        ret_id = ret["id"]
        ret_get = _parse_tool_data(
            await mcp_client.call_tool(
                "get_return_request", {"payload": {"return_request_id": ret_id}}
            )
        )
        assert isinstance(ret_get, dict) and ret_get["id"] == ret_id

        # 4. Create refund request (needs_information) + idempotent replay
        ref = _parse_tool_data(
            await mcp_client.call_tool(
                "create_refund_request",
                {
                    "payload": {
                        "order_id": order_id,
                        "return_request_id": ret_id,
                        "currency": "INR",
                        "reason": "Damaged",
                        "idempotency_key": f"mcp-ref-{suffix}",
                    }
                },
            )
        )
        assert isinstance(ref, dict)
        ref_id = ref["id"]
        assert ref["status"] == "needs_information"

        # 5. Submit additional evidence -> moves to awaiting_human_approval
        updated_ref = _parse_tool_data(
            await mcp_client.call_tool(
                "submit_refund_information",
                {
                    "payload": {
                        "refund_request_id": ref_id,
                        "evidence": {"urls": ["https://example.com/img.png"]},
                        "note": "Uploaded photo",
                    }
                },
            )
        )
        assert isinstance(updated_ref, dict)
        assert updated_ref["status"] == "awaiting_human_approval"

        # 6. Timeline
        timeline = _parse_tool_data(
            await mcp_client.call_tool(
                "get_refund_timeline",
                {"payload": {"refund_request_id": ref_id}},
            )
        )
        assert isinstance(timeline, dict) and len(timeline["events"]) >= 2

        # 7. Switch to reviewer staff token -> read-only approval queue & availability
        active_headers.clear()
        active_headers["Authorization"] = f"Bearer {rev_scoped}"
        queue = _parse_tool_data(
            await mcp_client.call_tool("list_pending_approvals", {"payload": {}})
        )
        assert isinstance(queue, list) and any(item["id"] == ref_id for item in queue)

        case = _parse_tool_data(
            await mcp_client.call_tool(
                "get_approval_case_details",
                {"payload": {"refund_request_id": ref_id}},
            )
        )
        assert isinstance(case, dict) and case["id"] == ref_id

        avail = _parse_tool_data(
            await mcp_client.call_tool("get_reviewer_availability", {"payload": {}})
        )
        assert isinstance(avail, dict) and avail["pending_approval_count"] >= 1

    # 8. Revoked JWT is rejected by MCP
    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as api_client:
        assert (
            api_client.post(
                "/api/v1/auth/logout",
                headers={"Authorization": f"Bearer {rev_scoped}"},
            ).status_code
            == 204
        )
    async with Client(mcp) as mcp_client:
        with pytest.raises(ToolError):
            await mcp_client.call_tool("list_pending_approvals", {"payload": {}})
