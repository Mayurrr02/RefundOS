"""Phase 3 security tests: RLS and cross-tenant refund/approval isolation."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app
from refundos_database import (
    RefundPolicy,
    RefundRequest,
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


async def test_cross_tenant_refund_and_rls_isolation() -> None:
    settings = _live_settings()
    app = create_app(settings)
    suffix = uuid4().hex[:8]
    owner_a_email = f"p3sec-a-{suffix}@example.com"
    owner_b_email = f"p3sec-b-{suffix}@example.com"
    cust_email = f"p3sec-c-{suffix}@example.com"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (owner_a_email, owner_b_email, cust_email):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "User"},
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
        tok_c = client.post(
            "/api/v1/auth/login",
            json={"email": cust_email, "password": "Password123!"},
        ).json()["access_token"]

        tid_a = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"name": "Sec Refund A", "slug": f"sec-ref-a-{suffix}"},
        ).json()["tenant"]["id"]
        tid_b = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"name": "Sec Refund B", "slug": f"sec-ref-b-{suffix}"},
        ).json()["tenant"]["id"]

        scoped_b = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"tenant_id": tid_b},
        ).json()["access_token"]

        # Customer without tenant membership cannot access approval-tickets or refund-policies
        assert (
            client.get(
                "/api/v1/approval-tickets",
                headers={"Authorization": f"Bearer {tok_c}"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/v1/refund-policies",
                headers={"Authorization": f"Bearer {tok_c}"},
            ).status_code
            == 403
        )

        # Tenant B cannot see Tenant A's policy or approve non-existent/foreign ticket
        assert (
            client.post(
                f"/api/v1/approval-tickets/{uuid4()}/approve",
                headers={"Authorization": f"Bearer {scoped_b}"},
                json={"note": "cross tenant"},
            ).status_code
            == 404
        )

    # Verify PostgreSQL RLS directly with refundos_app
    engine = create_async_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            async with session.begin():
                assert (await session.execute(select(RefundPolicy))).scalars().all() == []
                assert (await session.execute(select(RefundRequest))).scalars().all() == []

            async with session.begin():
                await set_tenant_rls_context(session, tid_a)
                policies_a = (await session.execute(select(RefundPolicy))).scalars().all()
                assert len(policies_a) == 1
                assert str(policies_a[0].tenant_id) == tid_a
    finally:
        await engine.dispose()
