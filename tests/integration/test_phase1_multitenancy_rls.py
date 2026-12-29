"""Real PostgreSQL RLS, non-owner role, auth, and tenant API integration tests."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app
from refundos_database import (
    TenantMembership,
    create_async_engine_from_url,
    create_session_factory,
    set_tenant_rls_context,
)
from sqlalchemy import select, text
from sqlalchemy.exc import ProgrammingError

pytestmark = pytest.mark.integration


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} environment variable must be set for integration tests")
    return value


def _live_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url=_require_env("DATABASE_URL"),
        redis_url=_require_env("REDIS_URL"),
        auth_token_secret=os.environ.get(
            "AUTH_TOKEN_SECRET",
            "integration_test_secret_key_at_least_32_chars",
        ),  # type: ignore[arg-type]
    )


async def test_refundos_app_role_has_nobyppassrls_and_rls_isolates_rows() -> None:
    database_url = _require_env("DATABASE_URL")
    engine = create_async_engine_from_url(database_url)
    session_factory = create_session_factory(engine)

    user_id = uuid4()
    tenant_a = uuid4()
    tenant_b = uuid4()
    membership_a = uuid4()
    membership_b = uuid4()

    try:
        async with session_factory() as session:
            async with session.begin():
                role_info = (
                    (
                        await session.execute(
                            text(
                                "SELECT current_user, rolsuper, rolbypassrls "
                                "FROM pg_roles WHERE rolname = current_user"
                            )
                        )
                    )
                    .mappings()
                    .one()
                )
                assert role_info["current_user"] == "refundos_app"
                assert role_info["rolsuper"] is False
                assert role_info["rolbypassrls"] is False

                # Create user and two tenants via SECURITY DEFINER functions
                await session.execute(
                    text(
                        "INSERT INTO users (id, email, password_hash, full_name) "
                        "VALUES (:id, :email, 'hash', 'RLS Tester')"
                    ),
                    {"id": user_id, "email": f"rls-{user_id}@example.com"},
                )
                await session.execute(
                    text("SELECT * FROM create_tenant_with_owner(:tid, :name, :slug, :uid, :mid)"),
                    {
                        "tid": tenant_a,
                        "name": "Tenant A",
                        "slug": f"tenant-a-{tenant_a.hex[:8]}",
                        "uid": user_id,
                        "mid": membership_a,
                    },
                )
                await session.execute(
                    text("SELECT * FROM create_tenant_with_owner(:tid, :name, :slug, :uid, :mid)"),
                    {
                        "tid": tenant_b,
                        "name": "Tenant B",
                        "slug": f"tenant-b-{tenant_b.hex[:8]}",
                        "uid": user_id,
                        "mid": membership_b,
                    },
                )

            # 1. Without app.current_tenant_id, RLS hides all tenant_memberships rows
            async with session.begin():
                rows = (await session.execute(select(TenantMembership))).scalars().all()
                assert rows == []

            # 2. Direct INSERT without matching RLS context must fail
            with pytest.raises(ProgrammingError):
                async with session.begin():
                    session.add(
                        TenantMembership(
                            id=uuid4(),
                            tenant_id=tenant_a,
                            user_id=uuid4(),
                            role="customer",
                            status="active",
                        )
                    )
                    await session.flush()

            # 3. With tenant_a RLS context, only tenant_a membership is visible
            async with session.begin():
                await set_tenant_rls_context(session, tenant_a)
                rows_a = (await session.execute(select(TenantMembership))).scalars().all()
                assert [r.tenant_id for r in rows_a] == [tenant_a]

            # 4. Subsequent transaction on same pooled connection must NOT leak tenant_a context
            async with session.begin():
                rows_after = (await session.execute(select(TenantMembership))).scalars().all()
                assert rows_after == []
    finally:
        await engine.dispose()


def test_auth_tenant_onboarding_memberships_and_logout_flow() -> None:
    app = create_app(_live_settings())
    suffix = uuid4().hex[:8]
    owner_email = f"Owner-{suffix}@Example.com"
    member_email = f"Member-{suffix}@Example.com"

    with TestClient(app, client=(f"test-{uuid4()}", 50000)) as client:
        # Register owner & member
        reg_owner = client.post(
            "/api/v1/auth/register",
            json={"email": owner_email, "password": "Password123!", "full_name": "Owner One"},
        )
        assert reg_owner.status_code == 201, reg_owner.text
        assert reg_owner.json()["email"] == owner_email.lower()
        assert "password_hash" not in reg_owner.json()

        dup_reg = client.post(
            "/api/v1/auth/register",
            json={"email": owner_email.lower(), "password": "Password123!", "full_name": "Dup"},
        )
        assert dup_reg.status_code == 409

        reg_member = client.post(
            "/api/v1/auth/register",
            json={"email": member_email, "password": "Password123!", "full_name": "Member One"},
        )
        assert reg_member.status_code == 201

        # Generic 401 for wrong password and unknown email
        bad_pw = client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "WrongPassword!"},
        )
        unknown_em = client.post(
            "/api/v1/auth/login",
            json={"email": f"nobody-{suffix}@example.com", "password": "Password123!"},
        )
        assert bad_pw.status_code == 401
        assert unknown_em.status_code == 401
        assert bad_pw.json()["error"]["message"] == unknown_em.json()["error"]["message"]

        # Login as owner
        login_owner = client.post(
            "/api/v1/auth/login",
            json={"email": owner_email, "password": "Password123!"},
        )
        assert login_owner.status_code == 200
        owner_token = login_owner.json()["access_token"]
        owner_headers = {"Authorization": f"Bearer {owner_token}"}

        # Create tenant
        tenant_resp = client.post(
            "/api/v1/tenants",
            headers=owner_headers,
            json={"name": "Acme Store", "slug": f"acme-{suffix}"},
        )
        assert tenant_resp.status_code == 201, tenant_resp.text
        tenant_id = tenant_resp.json()["tenant"]["id"]

        # List memberships
        memberships_resp = client.get("/api/v1/tenants/memberships", headers=owner_headers)
        assert memberships_resp.status_code == 200
        assert len(memberships_resp.json()) == 1
        assert memberships_resp.json()[0]["role"] == "owner"

        # /tenants/current requires switching into tenant
        assert client.get("/api/v1/tenants/current", headers=owner_headers).status_code == 403

        # Switch tenant
        switch_resp = client.post(
            "/api/v1/tenants/switch",
            headers=owner_headers,
            json={"tenant_id": tenant_id},
        )
        assert switch_resp.status_code == 200
        scoped_token = switch_resp.json()["access_token"]
        scoped_headers = {"Authorization": f"Bearer {scoped_token}"}

        assert client.get("/api/v1/tenants/current", headers=scoped_headers).status_code == 200

        # Add member as customer
        add_member = client.post(
            "/api/v1/tenants/current/members",
            headers=scoped_headers,
            json={"email": member_email, "role": "customer"},
        )
        assert add_member.status_code == 201, add_member.text
        membership_id = add_member.json()["id"]

        # Cannot add second owner
        add_owner = client.post(
            "/api/v1/tenants/current/members",
            headers=scoped_headers,
            json={"email": member_email, "role": "owner"},
        )
        assert add_owner.status_code == 409

        # Member logs in, switches, gets 403 on reviewer-check as customer
        login_member = client.post(
            "/api/v1/auth/login",
            json={"email": member_email, "password": "Password123!"},
        )
        member_token = login_member.json()["access_token"]
        member_switch = client.post(
            "/api/v1/tenants/switch",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"tenant_id": tenant_id},
        )
        member_scoped_headers = {"Authorization": f"Bearer {member_switch.json()['access_token']}"}
        assert (
            client.get(
                "/api/v1/tenants/current/reviewer-check",
                headers=member_scoped_headers,
            ).status_code
            == 403
        )

        # Owner promotes member to refund_reviewer -> reviewer-check returns 200
        promote = client.patch(
            f"/api/v1/tenants/current/members/{membership_id}",
            headers=scoped_headers,
            json={"role": "refund_reviewer"},
        )
        assert promote.status_code == 200
        assert (
            client.get(
                "/api/v1/tenants/current/reviewer-check",
                headers=member_scoped_headers,
            ).status_code
            == 200
        )

        # Platform endpoint rejects non-platform-admin
        assert client.get("/api/v1/platform/tenants", headers=scoped_headers).status_code == 403

        # Logout revokes token in Redis
        logout_resp = client.post("/api/v1/auth/logout", headers=scoped_headers)
        assert logout_resp.status_code == 204
        assert client.get("/api/v1/auth/me", headers=scoped_headers).status_code == 401
