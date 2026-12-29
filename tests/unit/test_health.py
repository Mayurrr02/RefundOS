"""Unit tests for health, readiness, API v1 status, CORS, and OpenAPI docs."""

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from refundos_api.config import Settings
from refundos_api.main import create_app

pytestmark = pytest.mark.unit


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_name="RefundOS API",
        environment="test",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test_db",
        redis_url="redis://localhost:6379/0",
        cors_origins=["http://localhost:3000"],
    )


@pytest.fixture
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    fake_engine = MagicMock()
    fake_engine.dispose = AsyncMock()
    fake_redis = MagicMock()
    fake_redis.aclose = AsyncMock()

    with (
        patch("refundos_api.main.create_async_engine_from_url", return_value=fake_engine),
        patch("refundos_api.main.create_session_factory", return_value=MagicMock()),
        patch("refundos_api.main.create_redis_client", return_value=fake_redis),
        patch(
            "refundos_api.main.check_database_health",
            new=AsyncMock(return_value=(True, 1.2, None)),
        ),
        patch(
            "refundos_api.main.check_redis_health",
            new=AsyncMock(return_value=(True, 0.8, None)),
        ),
    ):
        app = create_app(test_settings)
        with TestClient(app) as test_client:
            yield test_client


def test_liveness_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "RefundOS API"
    assert "x-correlation-id" in response.headers


def test_correlation_id_is_propagated(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Correlation-ID": "req-123"})
    assert response.status_code == 200
    assert response.headers["x-correlation-id"] == "req-123"


def test_readiness_ok_when_db_and_redis_healthy(client: TestClient) -> None:
    with (
        patch(
            "refundos_api.routers.health.check_database_health",
            new=AsyncMock(return_value=(True, 1.5, None)),
        ),
        patch(
            "refundos_api.routers.health.check_redis_health",
            new=AsyncMock(return_value=(True, 0.9, None)),
        ),
    ):
        response = client.get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["dependencies"]["postgresql"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "ok"


def test_readiness_503_when_dependency_unavailable(client: TestClient) -> None:
    with (
        patch(
            "refundos_api.routers.health.check_database_health",
            new=AsyncMock(return_value=(False, 5.0, "connection refused")),
        ),
        patch(
            "refundos_api.routers.health.check_redis_health",
            new=AsyncMock(return_value=(True, 0.9, None)),
        ),
    ):
        response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["dependencies"]["postgresql"]["status"] == "unavailable"
    assert body["dependencies"]["postgresql"]["detail"] == "connection refused"
    assert body["dependencies"]["redis"]["status"] == "ok"


def test_api_v1_status_and_openapi(client: TestClient) -> None:
    status_resp = client.get("/api/v1/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["api_version"] == "v1"

    openapi_resp = client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    paths = openapi_resp.json()["paths"]
    assert "/health" in paths
    assert "/health/ready" in paths
    assert "/api/v1/status" in paths


def test_cors_headers_for_configured_origin(client: TestClient) -> None:
    response = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"
