"""Unit tests for consistent API error response handling."""

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel
from refundos_api.config import Settings
from refundos_api.errors import AppError
from refundos_api.main import create_app

pytestmark = pytest.mark.unit


class _SampleBody(BaseModel):
    count: int


@contextmanager
def _mocked_test_client() -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        debug=False,
        database_url="postgresql+asyncpg://test:test@localhost:5432/test_db",
        redis_url="redis://localhost:6379/0",
    )
    app = create_app(settings)

    extra_router = APIRouter()

    @extra_router.get("/test-app-error")
    async def raise_app_error() -> None:
        raise AppError(
            code="sample_conflict",
            message="Sample conflict occurred",
            status_code=409,
            details={"field": "order_id"},
        )

    @extra_router.post("/test-validation")
    async def validate_body(body: _SampleBody) -> dict[str, int]:
        return {"count": body.count}

    @extra_router.get("/test-unhandled")
    async def raise_unhandled() -> None:
        raise RuntimeError("boom")

    app.include_router(extra_router)

    fake_engine = MagicMock(dispose=AsyncMock())
    fake_redis = MagicMock(aclose=AsyncMock())
    with (
        patch("refundos_api.main.create_async_engine_from_url", return_value=fake_engine),
        patch("refundos_api.main.create_session_factory", return_value=MagicMock()),
        patch("refundos_api.main.create_redis_client", return_value=fake_redis),
        patch(
            "refundos_api.main.check_database_health",
            new=AsyncMock(return_value=(True, 1.0, None)),
        ),
        patch(
            "refundos_api.main.check_redis_health",
            new=AsyncMock(return_value=(True, 1.0, None)),
        ),
        TestClient(app, raise_server_exceptions=False) as client,
    ):
        yield client


def test_not_found_returns_standard_error_envelope() -> None:
    with _mocked_test_client() as client:
        resp = client.get("/does-not-exist", headers={"X-Correlation-ID": "err-404"})
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"]["code"] == "http_404"
        assert body["correlation_id"] == "err-404"


def test_app_error_returns_standard_error_envelope() -> None:
    with _mocked_test_client() as client:
        resp = client.get("/test-app-error")
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"]["code"] == "sample_conflict"
        assert body["error"]["message"] == "Sample conflict occurred"
        assert body["error"]["details"] == {"field": "order_id"}
        assert body["correlation_id"] is not None


def test_validation_error_returns_standard_error_envelope() -> None:
    with _mocked_test_client() as client:
        resp = client.post("/test-validation", json={"count": "not-an-int"})
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"]["code"] == "validation_error"
        assert "errors" in body["error"]["details"]


def test_unhandled_exception_returns_500_without_leaking_trace() -> None:
    with _mocked_test_client() as client:
        resp = client.get("/test-unhandled")
        assert resp.status_code == 500
        body = resp.json()
        assert body["error"]["code"] == "internal_server_error"
        assert "boom" not in body["error"]["message"]
