"""Phase 1 security tests: cross-tenant isolation, spoofing, and platform audit logs."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app
from refundos_database import create_async_engine_from_url
from sqlalchemy import text

pytestmark = [pytest.mark.security, pytest.mark.integration]


def _live_settings() -> Settings:
    db_url = os.environ.get("DATABASE_URL")
    redis_url = os.environ.get("REDIS_URL")
    if not db_url or not redis_url:
        pytest.fail("DATABASE_URL and REDIS_URL must be set for Phase 1 security integration tests")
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


async def test_cross_tenant_isolation_spoofing_and_platform_audit() -> None:
    settings = _live_settings()
    app = create_app(settings)
    suffix = uuid4().hex[:8]
    user_a_email = f"sec-a-{suffix}@example.com"
    user_b_email = f"sec-b-{suffix}@example.com"
    admin_email = f"sec-admin-{suffix}@example.com"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        for email in (user_a_email, user_b_email, admin_email):
            resp = client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": "Password123!", "full_name": "Sec User"},
            )
            assert resp.status_code == 201

        token_a = client.post(
            "/api/v1/auth/login",
            json={"email": user_a_email, "password": "Password123!"},
        ).json()["access_token"]
        token_b = client.post(
            "/api/v1/auth/login",
            json={"email": user_b_email, "password": "Password123!"},
        ).json()["access_token"]
        token_admin = client.post(
            "/api/v1/auth/login",
            json={"email": admin_email, "password": "Password123!"},
        ).json()["access_token"]

        # User A creates Tenant A; User B creates Tenant B
        tenant_a_id = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {token_a}"},
            json={"name": "Sec Tenant A", "slug": f"sec-a-{suffix}"},
        ).json()["tenant"]["id"]
        tenant_b_id = client.post(
            "/api/v1/tenants",
            headers={"Authorization": f"Bearer {token_b}"},
            json={"name": "Sec Tenant B", "slug": f"sec-b-{suffix}"},
        ).json()["tenant"]["id"]

        # User B cannot switch into Tenant A
        spoof_switch = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {token_b}"},
            json={"tenant_id": tenant_a_id},
        )
        assert spoof_switch.status_code == 403

        # User B switches into Tenant B, then tries to spoof X-Tenant-ID for Tenant A
        scoped_b = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {token_b}"},
            json={"tenant_id": tenant_b_id},
        ).json()["access_token"]

        current_resp = client.get(
            "/api/v1/tenants/current",
            headers={
                "Authorization": f"Bearer {scoped_b}",
                "X-Tenant-ID": tenant_a_id,
            },
        )
        assert current_resp.status_code == 200
        assert current_resp.json()["id"] == tenant_b_id

        # Promote admin_email to platform admin via migration URL and verify audit log
        mig_url = os.environ.get("DATABASE_MIGRATION_URL") or settings.database_url
        mig_engine = create_async_engine_from_url(mig_url)
        try:
            async with mig_engine.begin() as conn:
                await conn.execute(
                    text("UPDATE users SET is_platform_admin = true WHERE email = :email"),
                    {"email": admin_email},
                )

            plat_resp = client.get(
                "/api/v1/platform/tenants",
                headers={"Authorization": f"Bearer {token_admin}"},
            )
            assert plat_resp.status_code == 200
            assert any(t["id"] == tenant_a_id for t in plat_resp.json())

            async with mig_engine.connect() as conn:
                audit_count = (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM audit_logs "
                            "WHERE action = 'platform.tenants.listed'"
                        )
                    )
                ).scalar_one()
                assert audit_count >= 1
        finally:
            await mig_engine.dispose()
