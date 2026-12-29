"""Phase 7 security tests: RLS on notifications and RBAC on operations."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app
from refundos_database import (
    InAppNotification,
    NotificationOutbox,
    NotificationPreference,
    create_async_engine_from_url,
    create_session_factory,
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


async def test_operations_rbac_and_notification_rls_isolation() -> None:
    settings = _live_settings()
    app = create_app(settings)
    suffix = uuid4().hex[:8]
    owner_email = f"p7sec-o-{suffix}@example.com"
    rev_email = f"p7sec-r-{suffix}@example.com"
    cust_email = f"p7sec-c-{suffix}@example.com"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (owner_email, rev_email, cust_email):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"email": email, "password": "Password123!", "full_name": "Sec"},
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

        tid = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"name": "P7 Sec", "slug": f"p7sec-{suffix}"},
        ).json()["tenant"]["id"]
        owner_scoped = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"tenant_id": tid},
        ).json()["access_token"]

        assert (
            client.post(
                "/api/v1/tenants/current/members",
                headers={"Authorization": f"Bearer {owner_scoped}"},
                json={"email": rev_email, "role": "refund_reviewer"},
            ).status_code
            == 201
        )
        rev_scoped = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {rev_tok}"},
            json={"tenant_id": tid},
        ).json()["access_token"]

        # Reviewer and customer cannot access /api/v1/operations/* (403)
        for tok in (rev_scoped, cust_tok):
            for path in (
                "/api/v1/operations/analytics",
                "/api/v1/operations/refunds",
                "/api/v1/operations/observability",
            ):
                assert (
                    client.get(path, headers={"Authorization": f"Bearer {tok}"}).status_code == 403
                )

    # Without RLS context, refundos_app sees 0 rows on Phase 7 notification tables
    engine = create_async_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session, session.begin():
            assert (await session.execute(select(NotificationOutbox))).scalars().all() == []
            assert (await session.execute(select(InAppNotification))).scalars().all() == []
            assert (await session.execute(select(NotificationPreference))).scalars().all() == []
    finally:
        await engine.dispose()
