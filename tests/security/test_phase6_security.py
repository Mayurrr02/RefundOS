"""Phase 6 security tests: separation of duties, RBAC, and cross-tenant isolation."""

import hashlib
import hmac
import json
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.dependencies import get_payment_adapter
from refundos_api.main import create_app
from refundos_api.payments import PaymentOrderResult, PaymentStatusResult
from refundos_database import PaymentAttemptStatus

pytestmark = [pytest.mark.security, pytest.mark.integration]


class _SecAdapter:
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


def test_separation_of_duties_and_cross_tenant_approval_isolation() -> None:
    webhook_secret = "whsec_p6_sec"
    app = create_app(_live_settings())
    app.dependency_overrides[get_payment_adapter] = lambda: _SecAdapter(webhook_secret)

    suffix = uuid4().hex[:8]
    owner_a = f"p6sec-oa-{suffix}@example.com"
    owner_b = f"p6sec-ob-{suffix}@example.com"
    slug_a = f"p6sec-a-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (owner_a, owner_b):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "Sec"},
                ).status_code
                == 201
            )

        tok_a = client.post(
            "/api/v1/auth/login",
            json={"email": owner_a, "password": "Password123!"},
        ).json()["access_token"]
        tok_b = client.post(
            "/api/v1/auth/login",
            json={"email": owner_b, "password": "Password123!"},
        ).json()["access_token"]

        tid_a = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"name": "P6 Sec A", "slug": slug_a},
        ).json()["tenant"]["id"]
        tid_b = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"name": "P6 Sec B", "slug": f"p6sec-b-{suffix}"},
        ).json()["tenant"]["id"]

        scoped_a = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"tenant_id": tid_a},
        ).json()["access_token"]
        scoped_b = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"tenant_id": tid_b},
        ).json()["access_token"]

        prod_id = client.post(
            "/api/v1/products",
            headers={"Authorization": f"Bearer {scoped_a}"},
            json={
                "name": "High Item",
                "slug": f"hi-{suffix}",
                "price_minor": 600_000,
                "stock_quantity": 5,
            },
        ).json()["id"]

        # Owner A buys from their own storefront and submits a refund request
        assert (
            client.post(
                f"/api/v1/storefront/{slug_a}/cart/items",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={"product_id": prod_id, "quantity": 1},
            ).status_code
            == 200
        )
        chk = client.post(
            f"/api/v1/storefront/{slug_a}/checkout",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"idempotency_key": f"p6sec-chk-{suffix}"},
        ).json()
        wh_payload = json.dumps(
            {
                "event": "payment.captured",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": f"pay_p6sec_{suffix}",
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
                headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": f"evt_{suffix}"},
            ).status_code
            == 200
        )

        ref = client.post(
            f"/api/v1/storefront/{slug_a}/refund-requests",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={
                "order_id": chk["order"]["id"],
                "currency": "INR",
                "reason": "Self-submitted",
                "idempotency_key": f"p6sec-ref-{suffix}",
            },
        )
        assert ref.status_code == 201
        ref_id = ref.json()["id"]

        # Separation of duties: Owner A cannot approve their own refund request -> 403
        self_approve = client.post(
            f"/api/v1/approval-tickets/{ref_id}/approve",
            headers={"Authorization": f"Bearer {scoped_a}"},
            json={"note": "Self approve attempt"},
        )
        assert self_approve.status_code == 403

        # Cross-tenant: Owner B cannot view or approve Tenant A's ticket -> 404
        assert (
            client.get(
                f"/api/v1/approval-tickets/{ref_id}",
                headers={"Authorization": f"Bearer {scoped_b}"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/approval-tickets/{ref_id}/approve",
                headers={"Authorization": f"Bearer {scoped_b}"},
                json={"note": "Cross tenant"},
            ).status_code
            == 404
        )
