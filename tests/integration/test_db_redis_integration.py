"""Real integration tests for PostgreSQL and Redis connectivity (no mocking)."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app
from refundos_api.redis import check_redis_health, close_redis_client, create_redis_client
from refundos_database import (
    TENANT_RLS_SETTING,
    check_database_health,
    create_async_engine_from_url,
    create_session_factory,
    set_tenant_rls_context,
)
from sqlalchemy import text

pytestmark = pytest.mark.integration


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} environment variable must be set for integration tests")
    return value


async def test_postgresql_connectivity_and_transaction_local_rls_context() -> None:
    database_url = _require_env("DATABASE_URL")
    engine = create_async_engine_from_url(database_url)
    session_factory = create_session_factory(engine)
    tenant_id = uuid4()

    try:
        ok, latency_ms, error = await check_database_health(engine)
        assert ok is True, f"PostgreSQL health check failed: {error}"
        assert latency_ms >= 0.0

        async with session_factory() as session:
            async with session.begin():
                await set_tenant_rls_context(session, tenant_id)
                result = await session.execute(
                    text("SELECT current_setting(:setting_name, true)"),
                    {"setting_name": TENANT_RLS_SETTING},
                )
                assert result.scalar_one() == str(tenant_id)

            # Outside the committed transaction, transaction-local setting must not leak.
            async with session.begin():
                result_after = await session.execute(
                    text("SELECT current_setting(:setting_name, true)"),
                    {"setting_name": TENANT_RLS_SETTING},
                )
                assert result_after.scalar_one() in (None, "")
    finally:
        await engine.dispose()


async def test_redis_connectivity() -> None:
    redis_url = _require_env("REDIS_URL")
    client = create_redis_client(redis_url)
    try:
        ok, latency_ms, error = await check_redis_health(client)
        assert ok is True, f"Redis health check failed: {error}"
        assert latency_ms >= 0.0
    finally:
        await close_redis_client(client)


def test_readiness_endpoint_against_live_services() -> None:
    database_url = _require_env("DATABASE_URL")
    redis_url = _require_env("REDIS_URL")
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url=database_url,
        redis_url=redis_url,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/health/ready")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "ok"
        assert body["dependencies"]["postgresql"]["status"] == "ok"
        assert body["dependencies"]["redis"]["status"] == "ok"
