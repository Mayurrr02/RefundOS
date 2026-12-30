"""Live PostgreSQL (refundos_app NOBYPASSRLS) & Redis integration tests for Phase 2."""

import hashlib
import hmac
import json
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from refundos_api.config import Settings
from refundos_api.dependencies import get_payment_adapter
from refundos_api.main import create_app
from refundos_api.payments import PaymentOrderResult, PaymentProviderError, PaymentStatusResult
from refundos_database import PaymentAttemptStatus

pytestmark = pytest.mark.integration


class _FakePaymentAdapter:
    provider_name = "razorpay"

    def __init__(self, webhook_secret: str, *, fail_next: bool = False) -> None:
        self.webhook_secret = webhook_secret
        self.fail_next = fail_next
        self.create_calls = 0

    async def create_order(
        self,
        *,
        amount_minor: int,
        currency: str,
        receipt: str,
        idempotency_key: str,
    ) -> PaymentOrderResult:
        _ = receipt, idempotency_key
        self.create_calls += 1
        if self.fail_next:
            raise PaymentProviderError("Simulated gateway timeout", code="payment_transport_error")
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
        pytest.fail("DATABASE_URL and REDIS_URL must be set for integration tests")
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        razorpay_key_id="rzp_test_public",
        razorpay_key_secret=SecretStr("checkout-test-secret"),
        razorpay_webhook_secret=SecretStr("webhook-test-secret"),
        database_url=db_url,
        redis_url=redis_url,
        auth_token_secret=os.environ.get(
            "AUTH_TOKEN_SECRET",
            "integration_test_secret_key_at_least_32_chars",
        ),  # type: ignore[arg-type]
    )


def test_storefront_checkout_inventory_idempotency_and_webhooks() -> None:
    webhook_secret = "test_whsec_phase2_123"
    fake_adapter = _FakePaymentAdapter(webhook_secret=webhook_secret)
    app = create_app(_live_settings())
    app.dependency_overrides[get_payment_adapter] = lambda: fake_adapter

    suffix = uuid4().hex[:8]
    owner_email = f"owner-p2-{suffix}@example.com"
    customer_email = f"cust-p2-{suffix}@example.com"
    tenant_slug = f"shop-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        # Register & login owner
        assert (
            client.post(
                "/api/v1/auth/register",
                json={"email": owner_email, "password": "Password123!", "full_name": "Shop Owner"},
            ).status_code
            == 201
        )
        owner_token = client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "Password123!"},
        ).json()["access_token"]

        tenant_id = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"name": "Phase2 Shop", "slug": tenant_slug},
        ).json()["tenant"]["id"]

        owner_scoped = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]
        owner_headers = {"Authorization": f"Bearer {owner_scoped}"}

        # Create active and inactive products
        p1 = client.post(
            "/api/v1/products",
            headers=owner_headers,
            json={
                "name": "Wireless Mouse",
                "slug": f"mouse-{suffix}",
                "sku": f"SKU-M-{suffix}",
                "price_minor": 25_000,
                "currency": "INR",
                "stock_quantity": 3,
                "is_active": True,
            },
        )
        assert p1.status_code == 201, p1.text
        p1_id = p1.json()["id"]

        p_inactive = client.post(
            "/api/v1/products",
            headers=owner_headers,
            json={
                "name": "Hidden Item",
                "slug": f"hidden-{suffix}",
                "price_minor": 10_000,
                "stock_quantity": 5,
                "is_active": False,
            },
        )
        assert p_inactive.status_code == 201

        # Public storefront lists only active products
        pub_list = client.get(f"/api/v1/storefront/{tenant_slug}/products")
        assert pub_list.status_code == 200
        assert [p["id"] for p in pub_list.json()] == [p1_id]

        # Register & login customer (no TenantMembership!)
        assert (
            client.post(
                "/api/v1/auth/register",
                json={
                    "email": customer_email,
                    "password": "Password123!",
                    "full_name": "Buyer One",
                },
            ).status_code
            == 201
        )
        cust_token = client.post(
            "/api/v1/auth/login",
            json={"email": customer_email, "password": "Password123!"},
        ).json()["access_token"]
        cust_headers = {"Authorization": f"Bearer {cust_token}"}

        # Add 2 units to cart
        cart_resp = client.post(
            f"/api/v1/storefront/{tenant_slug}/cart/items",
            headers=cust_headers,
            json={"product_id": p1_id, "quantity": 2},
        )
        assert cart_resp.status_code == 200, cart_resp.text
        assert cart_resp.json()["subtotal_minor"] == 50_000

        # Checkout with idempotency key
        idem_key = f"chk-{suffix}-0001"
        chk = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_headers,
            json={"idempotency_key": idem_key},
        )
        assert chk.status_code == 201, chk.text
        chk_body = chk.json()
        assert chk_body["replayed"] is False
        assert chk_body["order"]["status"] == "pending_payment"
        assert chk_body["order"]["subtotal_minor"] == 50_000
        assert chk_body["order"]["tax_minor"] == 9_000
        assert chk_body["order"]["shipping_minor"] == 5_000
        assert chk_body["order"]["total_minor"] == 64_000
        order_id = chk_body["order"]["id"]
        provider_order_id = chk_body["payment"]["provider_order_id"]

        # Stock decremented from 3 -> 1
        p1_after = client.get(f"/api/v1/products/{p1_id}", headers=owner_headers).json()
        assert p1_after["stock_quantity"] == 1

        # Idempotent replay does NOT call provider again or decrement stock
        chk_replay = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_headers,
            json={"idempotency_key": idem_key},
        )
        assert chk_replay.status_code == 201
        assert chk_replay.json()["replayed"] is True
        assert chk_replay.json()["order"]["id"] == order_id
        assert fake_adapter.create_calls == 1

        status = client.get("/api/v1/status")
        assert status.json()["razorpay_key_id"] == "rzp_test_public"
        assert "test-secret" not in status.text
        detail = f"/api/v1/storefront/{tenant_slug}/orders/{order_id}"
        verify = f"{detail}/verify-payment"
        callback = {
            "razorpay_order_id": provider_order_id,
            "razorpay_payment_id": f"pay_rzp_{suffix}",
            "razorpay_signature": hmac.new(
                b"checkout-test-secret",
                f"{provider_order_id}|pay_rzp_{suffix}".encode(),
                hashlib.sha256,
            ).hexdigest(),
        }
        assert client.post(verify, json=callback).status_code == 401
        assert client.post(verify, headers=owner_headers, json=callback).status_code == 404
        other_slug = f"other-{suffix}"
        assert (
            client.post(
                "/api/v1/tenants",
                headers={"Authorization": f"Bearer {owner_token}"},
                json={"name": "Other Shop", "slug": other_slug},
            ).status_code
            == 201
        )
        assert (
            client.post(
                verify.replace(tenant_slug, other_slug), headers=cust_headers, json=callback
            ).status_code
            == 404
        )
        for field, value, code in (
            ("razorpay_order_id", "order_other", 404),
            ("razorpay_payment_id", "pay_other", 400),
            ("razorpay_signature", "0" * 64, 400),
        ):
            assert (
                client.post(
                    verify, headers=cust_headers, json={**callback, field: value}
                ).status_code
                == code
            )
        assert client.post(verify, headers=cust_headers, json=callback).json() == {"verified": True}
        pending = client.get(detail, headers=cust_headers).json()
        assert pending["status"] == "pending_payment"
        assert pending["payment_attempts"][0]["status"] == "pending"
        assert pending["payment_attempts"][0]["provider_payment_id"] == f"pay_rzp_{suffix}"

        # Webhook: invalid signature -> 401
        wh_payload = json.dumps(
            {
                "event": "payment.captured",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": f"pay_rzp_{suffix}",
                            "order_id": provider_order_id,
                            "status": "captured",
                            "amount": chk_body["order"]["total_minor"],
                            "currency": "INR",
                        }
                    }
                },
            }
        ).encode("utf-8")
        bad_wh = client.post(
            "/api/v1/webhooks/payments/razorpay",
            content=wh_payload,
            headers={"X-Razorpay-Signature": "invalid", "X-Razorpay-Event-Id": f"evt-{suffix}-1"},
        )
        assert bad_wh.status_code == 401

        for body, code in (
            (wh_payload.replace(b"payment.captured", b"order.paid"), 200),
            (wh_payload.replace(b"64000", b"65000"), 400),
            (wh_payload.replace(b"INR", b"USD"), 400),
        ):
            signature = hmac.new(webhook_secret.encode(), body, hashlib.sha256).hexdigest()
            assert (
                client.post(
                    "/api/v1/webhooks/payments/razorpay",
                    content=body,
                    headers={"X-Razorpay-Signature": signature},
                ).status_code
                == code
            )
            assert client.get(detail, headers=cust_headers).json()["status"] == "pending_payment"

        # Webhook: valid signature -> Order becomes paid
        good_sig = hmac.new(webhook_secret.encode("utf-8"), wh_payload, hashlib.sha256).hexdigest()
        good_wh = client.post(
            "/api/v1/webhooks/payments/razorpay",
            content=wh_payload,
            headers={"X-Razorpay-Signature": good_sig, "X-Razorpay-Event-Id": f"evt-{suffix}-1"},
        )
        assert good_wh.status_code == 200, good_wh.text
        assert good_wh.json()["status"] == "processed"

        assert client.post(verify, headers=cust_headers, json=callback).status_code == 200

        # Duplicate webhook event -> already_processed
        dup_wh = client.post(
            "/api/v1/webhooks/payments/razorpay",
            content=wh_payload,
            headers={"X-Razorpay-Signature": good_sig, "X-Razorpay-Event-Id": f"evt-{suffix}-1"},
        )
        assert dup_wh.status_code == 200
        assert dup_wh.json()["status"] == "already_processed"

        # Out-of-order payment.failed after paid must NOT regress Order status
        fail_payload = json.dumps(
            {
                "event": "payment.failed",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": f"pay_rzp_{suffix}",
                            "order_id": provider_order_id,
                            "status": "failed",
                            "error_description": "late failure",
                        }
                    }
                },
            }
        ).encode("utf-8")
        fail_sig = hmac.new(
            webhook_secret.encode("utf-8"), fail_payload, hashlib.sha256
        ).hexdigest()
        fail_wh = client.post(
            "/api/v1/webhooks/payments/razorpay",
            content=fail_payload,
            headers={"X-Razorpay-Signature": fail_sig, "X-Razorpay-Event-Id": f"evt-{suffix}-2"},
        )
        assert fail_wh.status_code == 200

        order_detail = client.get(
            f"/api/v1/storefront/{tenant_slug}/orders/{order_id}",
            headers=cust_headers,
        )
        assert order_detail.status_code == 200
        assert order_detail.json()["status"] == "paid"
        assert order_detail.json()["payment_attempts"][0]["status"] == "captured"

        # Tenant admin /orders lists the order
        admin_orders = client.get("/api/v1/orders", headers=owner_headers)
        assert admin_orders.status_code == 200
        assert any(o["id"] == order_id for o in admin_orders.json())

        # Payment initiation failure -> Order is payment_failed, stock untouched
        fake_adapter.fail_next = True
        assert (
            client.post(
                f"/api/v1/storefront/{tenant_slug}/cart/items",
                headers=cust_headers,
                json={"product_id": p1_id, "quantity": 1},
            ).status_code
            == 200
        )
        failed_chk = client.post(
            f"/api/v1/storefront/{tenant_slug}/checkout",
            headers=cust_headers,
            json={"idempotency_key": f"chk-{suffix}-fail"},
        )
        assert failed_chk.status_code == 201
        assert failed_chk.json()["order"]["status"] == "payment_failed"
        assert failed_chk.json()["payment"]["status"] == "failed"
        p1_final = client.get(f"/api/v1/products/{p1_id}", headers=owner_headers).json()
        assert p1_final["stock_quantity"] == 1

        history = client.get(f"/api/v1/storefront/{tenant_slug}/orders", headers=cust_headers)
        assert history.status_code == 200
        by_id = {order["id"]: order for order in history.json()}
        assert by_id[order_id] == order_detail.json()
        failed = failed_chk.json()["order"]
        assert by_id[failed["id"]] == failed
