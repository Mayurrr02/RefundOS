"""Phase 2 security tests: PostgreSQL RLS and cross-tenant commerce isolation."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app
from refundos_database import (
    Product,
    create_async_engine_from_url,
    create_session_factory,
    set_tenant_rls_context,
)
from sqlalchemy import select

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


async def test_cross_tenant_commerce_api_and_rls_isolation() -> None:
    settings = _live_settings()
    app = create_app(settings)
    suffix = uuid4().hex[:8]
    owner_a_email = f"p2sec-a-{suffix}@example.com"
    owner_b_email = f"p2sec-b-{suffix}@example.com"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (owner_a_email, owner_b_email):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "Owner"},
                ).status_code
                == 201
            )

        tok_a = client.post(
            "/api/v1/auth/login",
            json={"email": owner_a_email, "password": "Password123!"},
        ).json()["access_token"]
        tok_b = client.post(
            "/api/v1/auth/login",
            json={"email": owner_b_email, "password": "Password123!"},
        ).json()["access_token"]

        tid_a = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"name": "Sec Shop A", "slug": f"sec-shop-a-{suffix}"},
        ).json()["tenant"]["id"]
        tid_b = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"name": "Sec Shop B", "slug": f"sec-shop-b-{suffix}"},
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

        prod_a = client.post(
            "/api/v1/products",
            headers={"Authorization": f"Bearer {scoped_a}"},
            json={
                "name": "Tenant A Secret Product",
                "slug": f"prod-a-{suffix}",
                "price_minor": 10_000,
                "stock_quantity": 10,
            },
        )
        assert prod_a.status_code == 201
        prod_a_id = prod_a.json()["id"]

        # Tenant B cannot see or update Tenant A's product via API
        assert (
            client.get(
                f"/api/v1/products/{prod_a_id}",
                headers={"Authorization": f"Bearer {scoped_b}"},
            ).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/v1/products/{prod_a_id}",
                headers={"Authorization": f"Bearer {scoped_b}"},
                json={"price_minor": 1},
            ).status_code
            == 404
        )

    # Verify PostgreSQL RLS directly with refundos_app
    engine = create_async_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            async with session.begin():
                assert (await session.execute(select(Product))).scalars().all() == []

            async with session.begin():
                await set_tenant_rls_context(session, tid_b)
                b_products = (await session.execute(select(Product))).scalars().all()
                assert all(str(p.id) != prod_a_id for p in b_products)
    finally:
        await engine.dispose()
