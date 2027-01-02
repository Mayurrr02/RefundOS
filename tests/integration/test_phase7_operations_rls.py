"""Live PostgreSQL (refundos_app NOBYPASSRLS) & Redis integration tests for Phase 7."""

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
from refundos_api.services import process_notification_outbox
from refundos_database import (
    NotificationEventType,
    NotificationOutbox,
    NotificationOutboxStatus,
    PaymentAttemptStatus,
    RefundExecutionStatus,
    create_async_engine_from_url,
    create_session_factory,
    set_tenant_rls_context,
)
from sqlalchemy import select

pytestmark = pytest.mark.integration


class _Phase7Adapter:
    provider_name = "razorpay"

    def __init__(self, webhook_secret: str) -> None:
        self.webhook_secret = webhook_secret
        self.created = 0
        self.fetched = 0
        self.amount = 0
        self.timeout_next = False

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
        self.created += 1
        self.amount = amount_minor
        if self.timeout_next:
            self.timeout_next = False
            raise PaymentProviderTimeoutError("Simulated timeout")
        return RefundOrderResult(
            provider="razorpay",
            provider_refund_id=f"rfnd_{uuid4().hex[:10]}",
            status=RefundExecutionStatus.PROCESSING
            if self.created == 1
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
        _ = provider_payment_id
        self.fetched += 1
        return RefundStatusResult(
            amount_minor=self.amount,
            currency="INR",
            provider="razorpay",
            provider_refund_id=provider_refund_id,
            status=RefundExecutionStatus.SUCCEEDED,
        )


class _FailingEmailTransport:
    async def send_email(self, *, to_email: str, subject: str, body: str) -> None:
        _ = to_email, subject, body
        raise RuntimeError("SMTP connection refused")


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


@pytest.mark.parametrize("mode", ["timeout", "lookup", "processed", "failed"])
async def test_phase7_notifications_analytics_reconcile_and_observability(mode: str) -> None:
    webhook_secret = "whsec_phase7"
    adapter = _Phase7Adapter(webhook_secret=webhook_secret)
    settings = _live_settings()
    app = create_app(settings)
    app.dependency_overrides[get_payment_adapter] = lambda: adapter

    suffix = uuid4().hex[:8]
    owner_email = f"p7-owner-{suffix}@example.com"
    cust_email = f"p7-cust-{suffix}@example.com"
    tenant_slug = f"p7-shop-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (owner_email, cust_email):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "P7 User"},
                ).status_code
                == 201
            )
        owner_tok = client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "Password123!"},
        ).json()["access_token"]
        cust_tok = client.post(
            "/api/v1/auth/login",
            json={"email": cust_email, "password": "Password123!"},
        ).json()["access_token"]
        cust_id = UUID(
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {cust_tok}"},
            ).json()["id"]
        )

        tenant_id = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"name": "P7 Shop", "slug": tenant_slug},
        ).json()["tenant"]["id"]
        owner_scoped = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]
        owner_h = {"Authorization": f"Bearer {owner_scoped}"}
        cust_h = {"Authorization": f"Bearer {cust_tok}", "X-Tenant-Slug": tenant_slug}

        prod_id = client.post(
            "/api/v1/products",
            headers=owner_h,
            json={
                "name": "Mouse",
                "slug": f"mouse-{suffix}",
                "price_minor": 100_000,
                "stock_quantity": 10,
            },
        ).json()["id"]

        assert (
            client.post(
                f"/api/v1/storefront/{tenant_slug}/cart/items",
                headers=cust_h,
                json={"product_id": prod_id, "quantity": 1},
            ).status_code
            == 200
        )
        chk = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_h,
            json={"idempotency_key": f"p7-chk-{suffix}"},
        ).json()
        wh_payload = json.dumps(
            {
                "event": "payment.captured",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": f"pay_p7_{suffix}",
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
            client.post(
                "/api/v1/webhooks/payments/razorpay",
                content=wh_payload,
                headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": f"evt_p7_{suffix}"},
            ).status_code
            == 200
        )

        # Trigger timeout during auto-approved refund -> creates reconciliation_pending outbox
        adapter.timeout_next = mode == "timeout"
        ref = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests",
            headers=cust_h,
            json={
                "order_id": chk["order"]["id"],
                "currency": "INR",
                "reason": "Defective",
                "idempotency_key": f"p7-ref-{suffix}",
            },
        )
        assert ref.status_code == 201
        detail = f"/api/v1/storefront/{tenant_slug}/refund-requests/{ref.json()['id']}"
        sync = detail + "/sync"
        assert client.post(sync, headers=owner_h).status_code == 404
        if mode == "timeout":
            assert client.post(sync, headers=cust_h).json()["status"] == "reconciliation_required"
            assert adapter.created == 1 and adapter.fetched == 0
        else:
            execution = ref.json()["latest_execution"]
            assert ref.json()["status"] == "processing"
            if mode == "lookup":
                assert client.post(sync, headers=cust_h).json()["status"] == "succeeded"
                assert client.post(sync, headers=cust_h).json()["status"] == "succeeded"
                assert adapter.fetched == 1
            else:

                def deliver(state: str, extra: int = 0, valid: bool = True) -> str:
                    data = json.dumps(
                        {
                            "event": "refund." + state,
                            "payload": {
                                "refund": {
                                    "entity": {
                                        "payment_id": f"pay_p7_{suffix}",
                                        "id": execution["provider_refund_id"],
                                        "amount": execution["amount_minor"] + extra,
                                        "currency": "INR",
                                        "status": state,
                                    }
                                }
                            },
                        }
                    ).encode()
                    signature = hmac.new(webhook_secret.encode(), data, hashlib.sha256).hexdigest()
                    response = client.post(
                        "/api/v1/webhooks/payments/razorpay",
                        content=data,
                        headers={"X-Razorpay-Signature": signature if valid else "bad"},
                    )
                    if not valid:
                        assert response.status_code == 401
                        return "invalid"
                    return str(response.json()["status"])

                assert deliver(mode, valid=False) == "invalid"
                assert deliver(mode, extra=1) == "ignored"
                assert deliver(mode) == "processed"
                assert deliver(mode) == "ignored"
                assert deliver("failed" if mode == "processed" else "processed") == "ignored"
            final = client.get(detail, headers=cust_h).json()
            assert final["status"] == ("failed" if mode == "failed" else "succeeded")
            assert final["latest_execution"]["reconciliation_status"] == "reconciled"
            timeline = client.get(detail + "/timeline", headers=cust_h).json()["events"]
            assert timeline[-1]["event_type"] == "execution." + final["status"]
            assert timeline[-1]["timestamp"] == final["latest_execution"]["completed_at"]
            assert adapter.created == 1
            return
        assert ref.json()["status"] == "reconciliation_required"

        # 1. Dispatch notifications -> delivered to InAppNotification
        disp = client.post("/api/v1/operations/notifications/dispatch", headers=owner_h)
        assert disp.status_code == 200
        assert disp.json()["delivered"] >= 2

        notifs = client.get("/api/v1/notifications", headers=cust_h)
        assert notifs.status_code == 200
        assert len(notifs.json()) >= 1
        notif_id = notifs.json()[0]["id"]

        marked = client.post(f"/api/v1/notifications/{notif_id}/read", headers=cust_h)
        assert marked.status_code == 200
        assert marked.json()["is_read"] is True

        # Preferences update
        pref = client.put(
            "/api/v1/notifications/preferences",
            headers=cust_h,
            json={"in_app_enabled": True, "email_enabled": False},
        )
        assert pref.status_code == 200
        assert pref.json()["email_enabled"] is False

        # 2. Analytics & CSV export
        analytics = client.get("/api/v1/operations/analytics", headers=owner_h)
        assert analytics.status_code == 200
        assert analytics.json()["reconciliation_backlog_count"] == 1
        assert "INR" in analytics.json()["currency_metrics"]

        assert analytics.json()["total_refund_requests"] == 1
        assert analytics.json()["currency_metrics"]["INR"]["total_pending_minor"] > 0
        matched = client.get(
            "/api/v1/operations/refunds",
            params={"search": ref.json()["id"][:8], "reconciliation_status": "pending"},
            headers=owner_h,
        )
        assert matched.json()["total"] == 1

        csv_resp = client.get("/api/v1/operations/analytics/export", headers=owner_h)
        assert csv_resp.status_code == 200
        assert "refund_request_id,order_id,status" in csv_resp.text

        # 3. Operations refund list & safe reconciliation
        ops_list = client.get(
            "/api/v1/operations/refunds?reconciliation_status=pending",
            headers=owner_h,
        )
        assert ops_list.status_code == 200
        assert ops_list.json()["total"] == 1

        rec = client.post("/api/v1/operations/reconcile", headers=owner_h)
        assert rec.status_code == 200
        assert rec.json()["reconciled_count"] == 1

        # 4. Observability & Prometheus /metrics
        obs = client.get("/api/v1/operations/observability", headers=owner_h)
        assert obs.status_code == 200
        assert "http_requests_total" in obs.json()["counters"]

        prom = client.get("/metrics")
        assert prom.status_code == 200
        assert "http_requests_total" in prom.text

    # 5. Outbox failure -> dead_letter after max_attempts=1
    engine = create_async_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session, session.begin():
            await set_tenant_rls_context(session, UUID(tenant_id))
            dl_entry = NotificationOutbox(
                id=uuid4(),
                tenant_id=UUID(tenant_id),
                recipient_user_id=cust_id,
                event_type=NotificationEventType.REFUND_EXECUTED.value,
                channel="email",
                idempotency_key=f"dl-test-{suffix}",
                payload={"refund_request_id": "r1"},
                rendered_subject="Subject",
                rendered_body="Body",
                status=NotificationOutboxStatus.PENDING.value,
                attempts=0,
                max_attempts=1,
            )
            session.add(dl_entry)
            await session.flush()

            res = await process_notification_outbox(
                session,
                tenant_id=UUID(tenant_id),
                email_transport=_FailingEmailTransport(),
            )
            assert res.dead_lettered == 1
            reloaded = (
                await session.execute(
                    select(NotificationOutbox).where(NotificationOutbox.id == dl_entry.id)
                )
            ).scalar_one()
            assert reloaded.status == NotificationOutboxStatus.DEAD_LETTER.value
    finally:
        await engine.dispose()
