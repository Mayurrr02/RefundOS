"""Unit tests for Pydantic Settings configuration."""

import pytest
from pydantic import ValidationError
from refundos_api.config import Settings

pytestmark = pytest.mark.unit


def test_settings_requires_database_and_redis_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_settings_parses_comma_separated_cors_origins() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://user:pass@localhost:5432/refundos",
        redis_url="redis://localhost:6379/0",
        cors_origins="http://localhost:3000, https://admin.example.com ",
    )
    assert settings.cors_origins == ["http://localhost:3000", "https://admin.example.com"]


def test_settings_parses_json_cors_origins() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://user:pass@localhost:5432/refundos",
        redis_url="redis://localhost:6379/0",
        cors_origins='["http://localhost:3000", "http://localhost:3001"]',
    )
    assert settings.cors_origins == ["http://localhost:3000", "http://localhost:3001"]


def test_settings_rejects_non_asyncpg_database_url() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            database_url="postgresql://user:pass@localhost:5432/refundos",
            redis_url="redis://localhost:6379/0",
        )


def test_settings_rejects_invalid_redis_url() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            database_url="postgresql+asyncpg://user:pass@localhost:5432/refundos",
            redis_url="http://localhost:6379/0",
        )


def test_compose_app_env_requires_production_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("AUTH_TOKEN_SECRET", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ValidationError, match="AUTH_TOKEN_SECRET"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            database_url="postgresql+asyncpg://user:pass@localhost/refundos",
            redis_url="redis://localhost:6379/0",
        )


def test_demo_provider_rejected_in_production() -> None:
    with pytest.raises(ValidationError, match="Simulated payments"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            environment="production",
            database_url="postgresql+asyncpg://localhost/test",
            redis_url="redis://localhost",
            payment_provider="demo",
        )
