"""Live PostgreSQL (refundos_app) & Redis integration tests for Phase 6 endpoints."""

import hashlib
import hmac
import json
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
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

pytestmark = pytest.mark.integration


class _Phase6Adapter:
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


def test_phase6_customer_evidence_eligibility_timeline_and_separated_approval_execution() -> None:
    webhook_secret = "whsec_phase6"
    adapter = _Phase6Adapter(webhook_secret=webhook_secret)
    app = create_app(_live_settings())
    app.dependency_overrides[get_payment_adapter] = lambda: adapter

    suffix = uuid4().hex[:8]
    owner_email = f"p6-owner-{suffix}@example.com"
    rev_email = f"p6-rev-{suffix}@example.com"
    cust_email = f"p6-cust-{suffix}@example.com"
    tenant_slug = f"p6-shop-{suffix}"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (owner_email, rev_email, cust_email):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "P6 User"},
                ).status_code
                == 201
            )
        owner_tok = client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "Password123!"},
        ).json()["access_token"]
        rev_tok = client.post(
            "/api/v1/auth/login",
            json={"email": rev_email, "password": "Password123!"},
        ).json()["access_token"]
        cust_tok = client.post(
            "/api/v1/auth/login",
            json={"email": cust_email, "password": "Password123!"},
        ).json()["access_token"]

        tenant_id = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"name": "P6 Shop", "slug": tenant_slug},
        ).json()["tenant"]["id"]
        owner_scoped = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"tenant_id": tenant_id},
        ).json()["access_token"]
        owner_h = {"Authorization": f"Bearer {owner_scoped}"}

        assert (
            client.post(
                "/api/v1/tenants/current/members",
                headers=owner_h,
                json={"email": rev_email, "role": "refund_reviewer"},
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

        # Policy: require evidence above 100000, threshold 500000
        assert (
            client.put(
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

        prod_id = client.post(
            "/api/v1/products",
            headers=owner_h,
            json={
                "name": "Monitor",
                "slug": f"mon-{suffix}",
                "price_minor": 600_000,
                "stock_quantity": 10,
            },
        ).json()["id"]

        def _place_and_capture(key: str) -> tuple[str, str]:
            assert (
                client.post(
                    f"/api/v1/storefront/{tenant_slug}/cart/items",
                    headers=cust_h,
                    json={"product_id": prod_id, "quantity": 1},
                ).status_code
                == 200
            )
            quote = client.get(f"/api/v1/storefront/{tenant_slug}/cart", headers=cust_h).json()
            assert (
                quote["total_minor"]
                == quote["subtotal_minor"] + quote["shipping_minor"] + quote["tax_minor"]
            )
            stale = client.post(
                f"/api/v1/storefront/{tenant_slug}/checkout",
                headers=cust_h,
                json={"idempotency_key": key, "expected_total_minor": quote["total_minor"] + 1},
            )
            assert stale.status_code == 409
            chk = client.post(
                f"/api/v1/storefront/{tenant_slug}/checkout",
                headers=cust_h,
                json={"idempotency_key": key},
            ).json()
            assert chk["order"]["total_minor"] == quote["total_minor"]
            unpaid = client.post(
                f"/api/v1/storefront/{tenant_slug}/returns",
                headers=cust_h,
                json={
                    "order_id": chk["order"]["id"],
                    "reason": "Dead pixels",
                    "items": [{"order_item_id": chk["order"]["items"][0]["id"], "quantity": 1}],
                },
            )
            assert unpaid.status_code == 400
            assert "order_not_returnable" in unpaid.text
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
                client.post(
                    "/api/v1/webhooks/payments/razorpay",
                    content=wh_payload,
                    headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": f"evt_{key}"},
                ).status_code
                == 200
            )
            return str(chk["order"]["id"]), str(chk["order"]["items"][0]["id"])

        order1_id, oi1_id = _place_and_capture(f"p6-o1-{suffix}")
        order2_id, _ = _place_and_capture(f"p6-o2-{suffix}")

        # 1. Read-only eligibility preview
        elig = client.get(
            f"/api/v1/storefront/{tenant_slug}/orders/{order1_id}/refund-eligibility",
            headers=cust_h,
        )
        assert elig.status_code == 200, elig.text
        assert elig.json()["eligible"] is True
        assert elig.json()["outcome"] == "needs_information"

        # 2. Create & list return requests
        ret = client.post(
            f"/api/v1/storefront/{tenant_slug}/returns",
            headers=cust_h,
            json={
                "order_id": order1_id,
                "reason": "Dead pixels",
                "items": [{"order_item_id": oi1_id, "quantity": 1}],
            },
        )
        assert ret.status_code == 201
        repeated_return = client.post(
            f"/api/v1/storefront/{tenant_slug}/returns",
            headers=cust_h,
            json=json.loads(ret.request.content),
        )
        assert repeated_return.status_code == 400
        preview = f"/api/v1/storefront/{tenant_slug}/orders/{order1_id}/refund-eligibility"
        for invalid in (0, -1, 2**31):
            response = client.get(
                preview, headers=cust_h, params={"requested_amount_minor": invalid}
            )
            assert response.status_code == 422
        unknown = client.get(preview, headers=cust_h, params={"return_request_id": str(uuid4())})
        assert unknown.status_code == 404
        ret_list = client.get(f"/api/v1/storefront/{tenant_slug}/returns", headers=cust_h)
        assert ret_list.status_code == 200
        assert len(ret_list.json()) == 1

        # 3. Create refund request -> needs_information
        refunds = f"/api/v1/storefront/{tenant_slug}/refund-requests"
        original = {
            "order_id": order1_id,
            "return_request_id": ret.json()["id"],
            "currency": "INR",
            "reason": "Dead pixels",
            "idempotency_key": f"p6-r1-{suffix}",
        }
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [
                pool.submit(client.post, refunds, headers=cust_h, json=original) for _ in range(2)
            ]
            ref1, retry = [attempt.result() for attempt in attempts]
        assert retry.status_code == 201
        assert retry.json() == ref1.json()
        assert ref1.status_code == 201
        ref1_id = ref1.json()["id"]
        assert ref1.json()["status"] == "needs_information"

        # 4. Evidence upload validation (bad MIME, empty, > 5 MB -> 422; valid PNG -> 200)
        bad_mime = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests/{ref1_id}/evidence",
            headers=cust_h,
            files={"file": ("malware.txt", b"hello", "text/plain")},
        )
        assert bad_mime.status_code == 422

        too_big = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests/{ref1_id}/evidence",
            headers=cust_h,
            files={"file": ("big.png", b"x" * (5 * 1024 * 1024 + 1), "image/png")},
        )
        assert too_big.status_code == 422

        good_ev = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests/{ref1_id}/evidence",
            headers=cust_h,
            files={"file": ("receipt.png", b"\x89PNG\r\n\x1a\n1234", "image/png")},
            data={"note": "Attached monitor photo"},
        )
        assert good_ev.status_code == 200, good_ev.text
        assert good_ev.json()["status"] == "awaiting_human_approval"
        assert good_ev.json()["evidence"]["files"][0]["filename"] == "receipt.png"

        file_id = good_ev.json()["evidence"]["files"][0]["file_id"]
        download = f"/api/v1/approval-tickets/{ref1_id}/evidence/{file_id}"
        assert client.get(download, headers=cust_h).status_code in (401, 403)
        attachment = client.get(download, headers=rev_h)
        assert attachment.status_code == 200
        assert attachment.content == b"\x89PNG\r\n\x1a\n1234"
        assert "no-store" in attachment.headers["Cache-Control"]
        duplicate = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests/{ref1_id}/evidence",
            headers=cust_h,
            files={"file": ("again.png", b"\x89PNG\r\n\x1a\n1234", "image/png")},
        )
        assert duplicate.status_code == 409

        # 5. Customer timeline (no authorization_id exposed)
        tl = client.get(
            f"/api/v1/storefront/{tenant_slug}/refund-requests/{ref1_id}/timeline",
            headers=cust_h,
        )
        assert tl.status_code == 200
        assert "authorization_id" not in tl.text
        assert len(tl.json()["events"]) >= 3

        # 6. Reviewer case detail
        case = client.get(f"/api/v1/approval-tickets/{ref1_id}", headers=rev_h)
        assert case.status_code == 200, case.text
        case_body = case.json()
        assert case_body["customer"]["email"] == cust_email.lower()
        assert case_body["order"]["id"] == order1_id
        assert case_body["payment"]["status"] == "captured"
        assert "authorization_id" not in case.text

        # 7. Reject with blank note -> 422
        assert (
            client.post(
                f"/api/v1/approval-tickets/{ref1_id}/reject",
                headers=rev_h,
                json={"note": "   "},
            ).status_code
            == 422
        )

        # 8. Approve does NOT execute payment inline; /execute executes once
        approved = client.post(
            f"/api/v1/approval-tickets/{ref1_id}/approve",
            headers=rev_h,
            json={"note": "Approved after reviewing PNG"},
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"
        assert adapter.refund_calls == 0

        # Duplicate approve -> 409
        assert (
            client.post(
                f"/api/v1/approval-tickets/{ref1_id}/approve",
                headers=rev_h,
                json={"note": "Dup"},
            ).status_code
            == 409
        )

        executed = client.post(
            f"/api/v1/refund-requests/{ref1_id}/execute",
            headers=rev_h,
        )
        assert executed.status_code == 200, executed.text
        assert executed.json()["status"] == "succeeded"
        assert adapter.refund_calls == 1

        history = client.get(refunds, headers=cust_h)
        assert history.status_code == 200
        assert history.json() == [executed.json()]
        replay = client.post(refunds, headers=cust_h, json=original)
        assert replay.json() == executed.json()
        changed = client.post(
            refunds, headers=cust_h, json={**original, "requested_amount_minor": 1}
        )
        assert changed.status_code == 409
        reused = client.post(
            refunds, headers=cust_h, json={**original, "idempotency_key": f"reuse-{suffix}"}
        )
        assert reused.status_code == 409
        assert adapter.refund_calls == 1

        # Second execute -> 409
        assert (
            client.post(
                f"/api/v1/refund-requests/{ref1_id}/execute",
                headers=rev_h,
            ).status_code
            == 409
        )

        # 9. Customer cancellation of awaiting_human_approval request
        ref2 = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests",
            headers=cust_h,
            json={
                "order_id": order2_id,
                "currency": "INR",
                "reason": "Cancel test",
                "evidence": {"note": "photo"},
                "idempotency_key": f"p6-r2-{suffix}",
            },
        )
        assert ref2.status_code == 201
        ref2_id = ref2.json()["id"]
        cancelled = client.post(
            f"/api/v1/storefront/{tenant_slug}/refund-requests/{ref2_id}/cancel",
            headers=cust_h,
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"

        history = client.get(refunds, headers=cust_h)
        assert history.json() == [cancelled.json(), executed.json()]
