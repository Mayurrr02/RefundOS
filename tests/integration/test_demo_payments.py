"""Exercise the real demo provider, policy, tenant isolation and authorization boundary."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app

pytestmark = pytest.mark.integration


def test_simulated_checkout_and_both_refund_paths() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url=os.environ["DATABASE_URL"],
        redis_url=os.environ["REDIS_URL"],
        payment_provider="demo",
    )
    slug = f"demo-{uuid4().hex[:10]}"
    store = f"/api/v1/storefront/{slug}"
    with TestClient(create_app(settings), client=(slug, 50000)) as client:
        assert client.get("/api/v1/status").json()["payment_provider"] == "demo"

        def register(role: str) -> dict[str, str]:
            creds = {"email": f"{role}-{slug}@example.com", "password": "DemoPassword123!"}
            response = client.post("/api/v1/auth/register", json={**creds, "full_name": role})
            assert response.status_code == 201, response.text
            token = client.post("/api/v1/auth/login", json=creds).json()["access_token"]
            return {"Authorization": f"Bearer {token}"}

        owner, customer = register("Owner"), register("Shopper")
        tenant = client.post("/api/v1/tenants", headers=owner, json={"name": "Demo", "slug": slug})
        scoped = client.post(
            "/api/v1/tenants/switch",
            headers=owner,
            json={"tenant_id": tenant.json()["tenant"]["id"]},
        )
        staff = {"Authorization": f"Bearer {scoped.json()['access_token']}"}
        for price, review in [(150_000, False), (1_200_000, True)]:
            product = client.post(
                "/api/v1/products",
                headers=staff,
                json={
                    "name": "Demo item",
                    "slug": f"item-{price}",
                    "price_minor": price,
                    "stock_quantity": 2,
                },
            ).json()
            cart = client.post(
                f"{store}/cart/items",
                headers=customer,
                json={"product_id": product["id"], "quantity": 1},
            )
            assert cart.status_code == 200
            body = {"idempotency_key": f"{slug}-{price}"}
            checkout = client.post(f"{store}/checkout", headers=customer, json=body).json()
            assert checkout["order"]["status"] == "paid"
            assert checkout["payment"]["provider"] == "demo"
            assert checkout["payment"]["status"] == "captured"
            replay = client.post(f"{store}/checkout", headers=customer, json=body).json()
            assert replay["replayed"] and replay["payment"]["id"] == checkout["payment"]["id"]
            response = client.post(
                f"{store}/refund-requests",
                headers=customer,
                json={
                    "order_id": checkout["order"]["id"],
                    "currency": "INR",
                    "reason": "Broken item",
                    "idempotency_key": f"refund-{slug}-{price}",
                },
            )
            assert response.status_code == 201, response.text
            refund = response.json()
            rid = refund["id"]
            execute = f"/api/v1/refund-requests/{rid}/execute"
            if review:
                assert refund["status"] == "awaiting_human_approval"
                # The successful low-value refund belongs to a different order.
                case = client.get(f"/api/v1/approval-tickets/{rid}", headers=staff).json()
                assert case["prior_refund_count"] == 0
                assert case["prior_refunded_amount_minor"] == 0
                approved = client.post(
                    f"/api/v1/approval-tickets/{rid}/approve", headers=staff, json={}
                )
                assert approved.json()["status"] == "approved", approved.text
                assert approved.json()["latest_execution"] is None
                assert client.post(execute, headers=customer).status_code == 403
                refund = client.post(execute, headers=staff).json()
            assert refund["status"] == "succeeded", refund
            assert refund["latest_execution"]["provider"] == "demo"
            assert refund["latest_execution"]["amount_minor"] == checkout["order"]["total_minor"]
            assert client.post(execute, headers=staff).status_code == 409
