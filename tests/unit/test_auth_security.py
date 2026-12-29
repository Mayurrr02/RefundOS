"""Unit tests for Phase 1 auth security utilities and schemas."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from pydantic import ValidationError
from refundos_api.auth.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from refundos_api.config import Settings
from refundos_shared_schemas import CreateTenantRequest, RegisterRequest

pytestmark = pytest.mark.unit


def _make_settings(*, secret: str = "test-secret-key-at-least-32-chars-long") -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test_db",
        redis_url="redis://localhost:6379/0",
        auth_token_secret=secret,  # type: ignore[arg-type]
    )


def test_argon2id_hash_and_verify() -> None:
    pw_hash = hash_password("StrongPass!123")
    assert pw_hash.startswith("$argon2id$")
    assert verify_password("StrongPass!123", pw_hash) is True
    assert verify_password("WrongPass!123", pw_hash) is False
    assert verify_password("StrongPass!123", "not-a-valid-hash") is False


def test_jwt_round_trip_with_and_without_tenant() -> None:
    settings = _make_settings()
    user_id = uuid4()
    tenant_id = uuid4()

    token, jti, expires_in = create_access_token(user_id=user_id, settings=settings)
    assert expires_in == 3600
    decoded = decode_access_token(token, settings)
    assert decoded.sub == user_id
    assert decoded.jti == jti
    assert decoded.tid is None

    scoped_token, _, _ = create_access_token(
        user_id=user_id,
        settings=settings,
        tenant_id=tenant_id,
    )
    decoded_scoped = decode_access_token(scoped_token, settings)
    assert decoded_scoped.tid == tenant_id


def test_jwt_rejects_expired_or_tampered_token() -> None:
    settings = _make_settings()
    expired_payload = {
        "sub": str(uuid4()),
        "jti": str(uuid4()),
        "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
        "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
    }
    expired_token = jwt.encode(
        expired_payload,
        "test-secret-key-at-least-32-chars-long",
        algorithm="HS256",
    )
    with pytest.raises(ValueError):
        decode_access_token(expired_token, settings)

    token, _, _ = create_access_token(user_id=uuid4(), settings=settings)
    other_settings = _make_settings(secret="another-secret-key-at-least-32-chars")
    with pytest.raises(ValueError):
        decode_access_token(token, other_settings)


def test_settings_requires_auth_secret_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTH_TOKEN_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            environment="production",
            database_url="postgresql+asyncpg://test:test@localhost:5432/test_db",
            redis_url="redis://localhost:6379/0",
        )


def test_register_and_tenant_schemas_validate_inputs() -> None:
    reg = RegisterRequest(
        email="  Alice@Example.COM ", password="Password123!", full_name=" Alice "
    )
    assert reg.email == "alice@example.com"
    assert reg.full_name == "Alice"

    with pytest.raises(ValidationError):
        RegisterRequest(email="not-an-email", password="Password123!", full_name="Alice")

    with pytest.raises(ValidationError):
        CreateTenantRequest(name="Acme", slug="Invalid Slug!")
