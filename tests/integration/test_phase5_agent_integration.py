"""Live PostgreSQL (refundos_app) + Redis + FastMCP + LangGraph integration tests."""

import hashlib
import hmac
import json
import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command
from redis.asyncio import Redis
from refundos_agent import (
    AgentCallerContext,
    DeterministicMockLLMProvider,
    FastMCPToolClient,
    RedisCheckpointSaver,
    build_refund_agent_graph,
    new_trace_id,
    run_agent_workflow,
)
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


class _Phase5Adapter:
    provider_name = "razorpay"

    def __init__(self, webhook_secret: str) -> None:
        self.webhook_secret = webhook_secret
        self.refund_calls = 0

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
        self.refund_calls += 1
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


async def test_langgraph_end_to_end_auto_refund_and_interrupt_resume() -> None:
    webhook_secret = "whsec_phase5"
    adapter = _Phase5Adapter(webhook_secret=webhook_secret)
    settings = _live_settings()
    app = create_app(settings)
    app.dependency_overrides[get_payment_adapter] = lambda: adapter

    suffix = uuid4().hex[:8]
    owner_email = f"p5-owner-{suffix}@example.com"
    cust_email = f"p5-cust-{suffix}@example.com"
    tenant_slug = f"p5-shop-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as api_client:
        for email in (owner_email, cust_email):
            assert (
                api_client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "P5 User"},
                ).status_code
                == 201
            )
        owner_tok = api_client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "Password123!"},
        ).json()["access_token"]
        cust_login = api_client.post(
            "/api/v1/auth/login",
            json={"email": cust_email, "password": "Password123!"},
        ).json()
        cust_tok = cust_login["access_token"]
        cust_me = api_client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {cust_tok}"},
        ).json()
        cust_user_id = UUID(cust_me["id"])

        tenant_id = api_client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"name": "P5 Shop", "slug": tenant_slug},
        ).json()["tenant"]["id"]
        owner_scoped = api_client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]
        owner_h = {"Authorization": f"Bearer {owner_scoped}"}

        # Require evidence above 300000 paise
        assert (
            api_client.put(
                "/api/v1/refund-policies",
                headers=owner_h,
                json={
                    "auto_refund_threshold_minor": 500_000,
                    "return_window_days": 30,
                    "require_evidence_above_minor": 300_000,
                },
            ).status_code
            == 200
        )

        p_low = api_client.post(
            "/api/v1/products",
            headers=owner_h,
            json={
                "name": "Cable",
                "slug": f"cable-{suffix}",
                "price_minor": 100_000,
                "stock_quantity": 10,
            },
        ).json()["id"]
        p_mid = api_client.post(
            "/api/v1/products",
            headers=owner_h,
            json={
                "name": "Keyboard",
                "slug": f"kb-{suffix}",
                "price_minor": 350_000,
                "stock_quantity": 10,
            },
        ).json()["id"]

        cust_h = {"Authorization": f"Bearer {cust_tok}"}

        def _checkout_and_capture(prod_id: str, key: str) -> str:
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
                json={"idempotency_key": key},
            ).json()
            wh_payload = json.dumps(
                {
                    "event": "payment.captured",
                    "payload": {
                        "payment": {
                            "entity": {
                                "id": f"pay_{key}",
                                "order_id": chk["payment"]["provider_order_id"],
                                "status": "captured",
                                "amount": chk["order"]["total_minor"],
                                "currency": "INR",
                            }
                        }
                    },
                }
            ).encode("utf-8")
            sig = hmac.new(webhook_secret.encode("utf-8"), wh_payload, hashlib.sha256).hexdigest()
            assert (
                api_client.post(
                    "/api/v1/webhooks/payments/razorpay",
                    content=wh_payload,
                    headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": f"evt_{key}"},
                ).status_code
                == 200
            )
            return str(chk["order"]["id"])

        order_low_id = _checkout_and_capture(p_low, f"p5-low-{suffix}")
        order_mid_id = _checkout_and_capture(p_mid, f"p5-mid-{suffix}")

    redis_client = Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
    try:
        mcp_server = create_mcp_server(
            settings,
            auth_header_provider=lambda: {
                "Authorization": f"Bearer {cust_tok}",
                "X-Tenant-Slug": tenant_slug,
            },
            payment_adapter=adapter,
        )
        mcp_client = FastMCPToolClient(mcp_server)
        checkpointer = RedisCheckpointSaver(redis_client)
        caller_ctx = AgentCallerContext(
            tenant_id=UUID(tenant_id),
            user_id=cust_user_id,
            trace_id=new_trace_id(),
        )
        graph = build_refund_agent_graph(
            caller_ctx=caller_ctx,
            llm=DeterministicMockLLMProvider(),
            mcp_client=mcp_client,
            checkpointer=checkpointer,
        )

        # 1. Auto-approved low-value refund via LangGraph -> MCP -> backend
        res_low = await run_agent_workflow(
            graph=graph,
            caller_ctx=caller_ctx,
            thread_id=f"thr-low-{suffix}",
            input_state={
                "user_message": "Please refund my defective cable",
                "order_id": order_low_id,
                "idempotency_key": f"ag-low-{suffix}",
            },
        )
        assert res_low["refund_request"]["status"] == "succeeded"
        assert adapter.refund_calls == 1

        # Verify tenant-scoped Redis checkpoint key exists
        keys = await redis_client.keys(f"agent:ckpt:{tenant_id}:thr-low-{suffix}:*")
        assert len(keys) >= 1

        # 2. Mid-value refund requires evidence -> pauses on interrupt -> resumes with evidence
        thread_mid = f"thr-mid-{suffix}"
        paused = await run_agent_workflow(
            graph=graph,
            caller_ctx=caller_ctx,
            thread_id=thread_mid,
            input_state={
                "user_message": "Please refund my damaged keyboard",
                "order_id": order_mid_id,
                "idempotency_key": f"ag-mid-{suffix}",
            },
        )
        assert "__interrupt__" in paused

        resumed = await run_agent_workflow(
            graph=graph,
            caller_ctx=caller_ctx,
            thread_id=thread_mid,
            input_state=Command(
                resume={
                    "evidence": {"urls": ["https://example.com/kb.jpg"]},
                    "note": "Photo of broken key",
                }
            ),
        )
        assert resumed["refund_request"]["status"] == "succeeded"
        assert adapter.refund_calls == 2
    finally:
        await redis_client.aclose()
