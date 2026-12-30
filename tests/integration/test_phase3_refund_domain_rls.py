"""Live PostgreSQL (refundos_app NOBYPASSRLS) & Redis integration tests for Phase 3."""

import hashlib
import hmac
import json
import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.dependencies import get_payment_adapter
from refundos_api.main import create_app
from refundos_api.payments import (
    PaymentOrderResult,
    PaymentProviderTimeoutError,
    PaymentStatusResult,
    RefundOrderResult,
    RefundStatusResult,
)
from refundos_api.services import reconcile_pending_refund_executions
from refundos_database import (
    PaymentAttemptStatus,
    RefundExecution,
    RefundExecutionStatus,
    create_async_engine_from_url,
    create_session_factory,
    set_tenant_rls_context,
)

pytestmark = pytest.mark.integration


class _Phase3FakeAdapter:
    provider_name = "razorpay"

    def __init__(self, webhook_secret: str) -> None:
        self.webhook_secret = webhook_secret
        self.pending_refund = False
        self.status_calls = 0
        self.timeout_next_refund = False
        self.refund_calls: list[tuple[str, int, str]] = []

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
        _ = notes
        self.refund_calls.append((provider_payment_id, amount_minor, idempotency_key))
        if self.timeout_next_refund:
            self.timeout_next_refund = False
            raise PaymentProviderTimeoutError("Simulated refund timeout")
        return RefundOrderResult(
            provider="razorpay",
            provider_refund_id=f"rfnd_{uuid4().hex[:10]}",
            status=RefundExecutionStatus.PROCESSING
            if self.pending_refund
            else RefundExecutionStatus.SUCCEEDED,
            amount_minor=amount_minor,
            currency=currency,
        )

    async def fetch_refund_status(
        self,
        *,
        provider_refund_id: str,
        provider_payment_id: str | None = None,
    ) -> RefundStatusResult:
        self.status_calls += 1
        assert provider_payment_id == self.refund_calls[-1][0]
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


def _capture_order_via_webhook(
    client: TestClient,
    *,
    webhook_secret: str,
    provider_order_id: str,
    amount: int,
    suffix: str,
) -> None:
    payload = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": f"pay_rzp_{suffix}",
                        "order_id": provider_order_id,
                        "status": "captured",
                        "amount": amount,
                        "currency": "INR",
                    }
                }
            },
        }
    ).encode("utf-8")
    sig = hmac.new(webhook_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    resp = client.post(
        "/api/v1/webhooks/payments/razorpay",
        content=payload,
        headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": f"evt-{suffix}"},
    )
    assert resp.status_code == 200, resp.text


async def test_phase3_auto_approve_human_approval_reject_and_timeout_reconciliation() -> None:
    webhook_secret = "test_whsec_phase3"
    adapter = _Phase3FakeAdapter(webhook_secret=webhook_secret)
    settings = _live_settings()
    app = create_app(settings)
    app.dependency_overrides[get_payment_adapter] = lambda: adapter

    suffix = uuid4().hex[:8]
    owner_email = f"p3-owner-{suffix}@example.com"
    reviewer_email = f"p3-rev-{suffix}@example.com"
    cust_email = f"p3-cust-{suffix}@example.com"
    tenant_slug = f"p3-shop-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (owner_email, reviewer_email, cust_email):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "User"},
                ).status_code
                == 201
            )

        owner_tok = client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "Password123!"},
        ).json()["access_token"]
        rev_tok = client.post(
            "/api/v1/auth/login",
            json={"email": reviewer_email, "password": "Password123!"},
        ).json()["access_token"]
        cust_tok = client.post(
            "/api/v1/auth/login",
            json={"email": cust_email, "password": "Password123!"},
        ).json()["access_token"]

        tenant_id = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"name": "Refund Shop", "slug": tenant_slug},
        ).json()["tenant"]["id"]

        owner_scoped = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]
        owner_h = {"Authorization": f"Bearer {owner_scoped}"}

        # Add reviewer
        assert (
            client.post(
                "/api/v1/tenants/current/members",
                headers=owner_h,
                json={"email": reviewer_email, "role": "refund_reviewer"},
            ).status_code
            == 201
        )
        rev_scoped = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {rev_tok}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]
        rev_h = {"Authorization": f"Bearer {rev_scoped}"}
        cust_h = {"Authorization": f"Bearer {cust_tok}"}

        # Verify default v1 policy exists with 500000 paise (INR 5,000)
        policies = client.get("/api/v1/refund-policies", headers=owner_h)
        assert policies.status_code == 200
        assert policies.json()[0]["version"] == 1
        assert policies.json()[0]["auto_refund_threshold_minor"] == 500_000

        # Update policy to v2 (still 500000 threshold, require_evidence_above_minor=900000)
        pol_v2 = client.put(
            "/api/v1/refund-policies",
            headers=owner_h,
            json={
                "auto_refund_threshold_minor": 500_000,
                "return_window_days": 30,
                "require_evidence_above_minor": 900_000,
            },
        )
        assert pol_v2.status_code == 200
        assert pol_v2.json()["version"] == 2
        assert len(client.get("/api/v1/refund-policies", headers=owner_h).json()) == 2

        # Create 2 products: low-value (200_000) and high-value (600_000)
        p_low = client.post(
            "/api/v1/products",
            headers=owner_h,
            json={
                "name": "Low Item",
                "slug": f"low-{suffix}",
                "price_minor": 200_000,
                "stock_quantity": 10,
            },
        ).json()["id"]
        p_high = client.post(
            "/api/v1/products",
            headers=owner_h,
            json={
                "name": "High Item",
                "slug": f"high-{suffix}",
                "price_minor": 600_000,
                "stock_quantity": 10,
            },
        ).json()["id"]

        # 1. Low-value order (<= 5000 INR) -> auto-approved & executed once
        assert (
            client.post(
                f"/api/v1/storefront/{tenant_slug}/cart/items",
                headers=cust_h,
                json={"product_id": p_low, "quantity": 1},
            ).status_code
            == 200
        )
        chk1 = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_h,
            json={"idempotency_key": f"ord1-{suffix}"},
        ).json()
        _capture_order_via_webhook(
            client,
            webhook_secret=webhook_secret,
            provider_order_id=chk1["payment"]["provider_order_id"],
            amount=chk1["order"]["total_minor"],
            suffix=f"1-{suffix}",
        )

        ref1 = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests",
            headers=cust_h,
            json={
                "order_id": chk1["order"]["id"],
                "currency": "INR",
                "reason": "Defective item",
                "idempotency_key": f"ref1-{suffix}",
            },
        )
        assert ref1.status_code == 201, ref1.text
        assert ref1.json()["status"] == "succeeded"
        assert ref1.json()["latest_decision"]["outcome"] == "auto_approved"
        assert len(adapter.refund_calls) == 1

        history_path = f"/api/v1/storefront/{tenant_slug}/refund-requests"
        assert client.get(history_path).status_code == 401
        assert client.get(history_path, headers=owner_h).json() == []
        history = client.get(history_path, headers=cust_h)
        assert history.status_code == 200
        assert history.json() == [ref1.json()]
        other_slug = f"other-{suffix}"
        assert (
            client.post(
                "/api/v1/tenants",
                headers={"Authorization": f"Bearer {owner_tok}"},
                json={"name": "Other Shop", "slug": other_slug},
            ).status_code
            == 201
        )
        assert (
            client.get(history_path.replace(tenant_slug, other_slug), headers=cust_h).json() == []
        )

        # 2. High-value order (> 5000 INR) -> awaiting_human_approval -> approve -> execute
        assert (
            client.post(
                f"/api/v1/storefront/{tenant_slug}/cart/items",
                headers=cust_h,
                json={"product_id": p_high, "quantity": 1},
            ).status_code
            == 200
        )
        chk2 = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_h,
            json={"idempotency_key": f"ord2-{suffix}"},
        ).json()
        _capture_order_via_webhook(
            client,
            webhook_secret=webhook_secret,
            provider_order_id=chk2["payment"]["provider_order_id"],
            amount=chk2["order"]["total_minor"],
            suffix=f"2-{suffix}",
        )

        ref2 = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests",
            headers=cust_h,
            json={
                "order_id": chk2["order"]["id"],
                "currency": "INR",
                "reason": "Wrong model delivered",
                "evidence": {"urls": ["https://example.com/photo.jpg"]},
                "idempotency_key": f"ref2-{suffix}",
            },
        )
        assert ref2.status_code == 201, ref2.text
        ref2_id = ref2.json()["id"]
        assert ref2.json()["status"] == "awaiting_human_approval"
        assert len(adapter.refund_calls) == 1

        # Reviewer sees ticket and approves
        tickets = client.get("/api/v1/approval-tickets", headers=rev_h)
        assert tickets.status_code == 200
        assert any(t["id"] == ref2_id for t in tickets.json())

        approved = client.post(
            f"/api/v1/approval-tickets/{ref2_id}/approve",
            headers=rev_h,
            json={"note": "Verified photo evidence"},
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"
        assert len(adapter.refund_calls) == 1

        executed = client.post(
            f"/api/v1/refund-requests/{ref2_id}/execute",
            headers=rev_h,
        )
        assert executed.status_code == 200, executed.text
        assert executed.json()["status"] == "succeeded"
        assert len(adapter.refund_calls) == 2

        # Second approve attempt is rejected (409)
        assert (
            client.post(
                f"/api/v1/approval-tickets/{ref2_id}/approve",
                headers=rev_h,
                json={"note": "Duplicate"},
            ).status_code
            == 409
        )

        # 3. Rejection never executes payment; timeout triggers reconciliation_required
        assert (
            client.post(
                f"/api/v1/storefront/{tenant_slug}/cart/items",
                headers=cust_h,
                json={"product_id": p_high, "quantity": 1},
            ).status_code
            == 200
        )
        chk3 = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_h,
            json={"idempotency_key": f"ord3-{suffix}"},
        ).json()
        _capture_order_via_webhook(
            client,
            webhook_secret=webhook_secret,
            provider_order_id=chk3["payment"]["provider_order_id"],
            amount=chk3["order"]["total_minor"],
            suffix=f"3-{suffix}",
        )
        ref3 = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests",
            headers=cust_h,
            json={
                "order_id": chk3["order"]["id"],
                "currency": "INR",
                "reason": "Changed mind",
                "evidence": {"urls": ["https://example.com/p2.jpg"]},
                "idempotency_key": f"ref3-{suffix}",
            },
        )
        ref3_id = ref3.json()["id"]
        rej = client.post(
            f"/api/v1/approval-tickets/{ref3_id}/reject",
            headers=rev_h,
            json={"note": "Outside policy"},
        )
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"
        assert len(adapter.refund_calls) == 2

        # 4. Timeout during execution -> reconciliation_required -> reconciled
        assert (
            client.post(
                f"/api/v1/storefront/{tenant_slug}/cart/items",
                headers=cust_h,
                json={"product_id": p_low, "quantity": 1},
            ).status_code
            == 200
        )
        chk4 = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_h,
            json={"idempotency_key": f"ord4-{suffix}"},
        ).json()
        _capture_order_via_webhook(
            client,
            webhook_secret=webhook_secret,
            provider_order_id=chk4["payment"]["provider_order_id"],
            amount=chk4["order"]["total_minor"],
            suffix=f"4-{suffix}",
        )
        adapter.timeout_next_refund = True
        ref4 = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests",
            headers=cust_h,
            json={
                "order_id": chk4["order"]["id"],
                "currency": "INR",
                "reason": "Damaged",
                "idempotency_key": f"ref4-{suffix}",
            },
        )
        assert ref4.status_code == 201
        assert ref4.json()["status"] == "reconciliation_required"
        assert ref4.json()["latest_execution"]["reconciliation_status"] == "pending"

        assert ref4.json()["latest_execution"]["last_error_detail"] is None
        path = f"/api/v1/storefront/{tenant_slug}/refund-requests"
        body = {
            "order_id": chk4["order"]["id"],
            "currency": "INR",
            "reason": "Damaged",
            "idempotency_key": f"ref4-{suffix}",
        }
        assert client.post(path, headers=cust_h, json=body).json()["id"] == ref4.json()["id"]
        eligibility = client.get(
            f"/api/v1/storefront/{tenant_slug}/orders/{chk4['order']['id']}/refund-eligibility",
            headers=cust_h,
        )
        assert eligibility.json()["remaining_refundable_minor"] == 0
        duplicate = client.post(
            path, headers=cust_h, json={**body, "idempotency_key": f"duplicate-{suffix}"}
        )
        assert duplicate.status_code == 201
        assert duplicate.json()["status"] == "rejected"
        assert duplicate.json()["latest_execution"] is None
        history = client.get(history_path, headers=cust_h).json()
        assert history[0]["id"] == duplicate.json()["id"]
        assert history[0]["latest_decision"]["rule_ids"] == ["duplicate_active_request_check"]
        assert history[1]["id"] == ref4.json()["id"]
        assert history[1]["latest_execution"]["last_error_detail"] is None
        assert len(adapter.refund_calls) == 3
        ops = client.get(
            "/api/v1/operations/refunds", headers=owner_h, params={"search": ref4.json()["id"]}
        )
        assert (
            ops.json()["items"][0]["executions"][0]["last_error_detail"]
            == "Simulated refund timeout"
        )

    # Reconcile via durable DB helper (simulating worker restart)
    engine = create_async_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session, session.begin():
            await set_tenant_rls_context(session, UUID(tenant_id))
            row = await session.get(RefundExecution, UUID(ref4.json()["latest_execution"]["id"]))
            assert row is not None
            key = row.idempotency_key
            row.idempotency_key = f"refund:{ref4.json()['id']}"
            await session.flush()
            assert not await reconcile_pending_refund_executions(
                session, tenant_id=UUID(tenant_id), payment_adapter=adapter
            )
            assert row.reconciliation_status == "discrepancy"
            assert len(adapter.refund_calls) == 3
            # Restore the new execution fixture, then simulate a second lost response.
            row.idempotency_key = key
            row.reconciliation_status = "pending"
            await session.flush()
            adapter.timeout_next_refund = True
            assert not await reconcile_pending_refund_executions(
                session, tenant_id=UUID(tenant_id), payment_adapter=adapter
            )
            assert row.status == "reconciliation_required"
            adapter.pending_refund = True
            assert not await reconcile_pending_refund_executions(
                session, tenant_id=UUID(tenant_id), payment_adapter=adapter
            )
            assert row.status == "processing"
            assert row.provider_refund_id
            assert len(adapter.refund_calls) == 5
            assert adapter.status_calls == 0
            reconciled = await reconcile_pending_refund_executions(
                session,
                tenant_id=UUID(tenant_id),
                payment_adapter=adapter,
            )
            assert adapter.status_calls == 1
            assert len(reconciled) == 1
            assert reconciled[0].status == "succeeded"
            assert reconciled[0].reconciliation_status == "reconciled"
            assert reconciled[0].idempotency_key == key
            assert reconciled[0].last_error_detail is None
            assert len(adapter.refund_calls) == 5
            assert adapter.refund_calls[-3:] == [adapter.refund_calls[-1]] * 3
            assert not await reconcile_pending_refund_executions(
                session, tenant_id=UUID(tenant_id), payment_adapter=adapter
            )
            assert len(adapter.refund_calls) == 5
    finally:
        await engine.dispose()
