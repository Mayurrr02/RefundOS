"""Password hashing, HS256 JWT management, and Redis token revocation."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from jwt import InvalidTokenError
from redis.asyncio import Redis

from refundos_api.config import Settings

_password_hasher = PasswordHasher()
REVOKED_TOKEN_KEY_PREFIX = "auth:revoked:"


@dataclass(frozen=True, slots=True)
class TokenPayload:
    """Validated claims extracted from an access JWT."""

    sub: UUID
    jti: str
    exp: int
    iat: int
    tid: UUID | None = None


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _get_signing_secret(settings: Settings) -> str:
    if settings.auth_token_secret is None:
        raise ValueError("AUTH_TOKEN_SECRET must be configured for JWT operations")
    return settings.auth_token_secret.get_secret_value()


def create_access_token(
    *,
    user_id: UUID,
    settings: Settings,
    tenant_id: UUID | None = None,
) -> tuple[str, str, int]:
    """Create an HS256 JWT access token and return (token, jti, expires_in_seconds)."""
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=settings.auth_token_expire_minutes)
    exp_dt = now + expires_delta
    jti = str(uuid4())

    payload: dict[str, str | int] = {
        "sub": str(user_id),
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(exp_dt.timestamp()),
    }
    if tenant_id is not None:
        payload["tid"] = str(tenant_id)

    token = jwt.encode(
        payload,
        _get_signing_secret(settings),
        algorithm=settings.auth_token_algorithm,
    )
    return token, jti, int(expires_delta.total_seconds())


def decode_access_token(token: str, settings: Settings) -> TokenPayload:
    """Decode and validate an HS256 JWT access token."""
    try:
        raw = jwt.decode(
            token,
            _get_signing_secret(settings),
            algorithms=[settings.auth_token_algorithm],
            options={"require": ["sub", "jti", "exp", "iat"]},
        )
        sub = UUID(str(raw["sub"]))
        jti = str(raw["jti"])
        exp = int(raw["exp"])
        iat = int(raw["iat"])
        raw_tid = raw.get("tid")
        tid = UUID(str(raw_tid)) if raw_tid is not None else None
        return TokenPayload(sub=sub, jti=jti, exp=exp, iat=iat, tid=tid)
    except (InvalidTokenError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid or expired token") from exc


async def revoke_token(redis_client: Redis, jti: str, exp_timestamp: int) -> None:
    """Record a revoked token JTI in Redis until its expiration timestamp."""
    ttl = max(1, exp_timestamp - int(datetime.now(UTC).timestamp()))
    await redis_client.setex(f"{REVOKED_TOKEN_KEY_PREFIX}{jti}", ttl, "1")


async def is_token_revoked(redis_client: Redis, jti: str) -> bool:
    """Check whether a token JTI has been revoked in Redis."""
    result = await redis_client.exists(f"{REVOKED_TOKEN_KEY_PREFIX}{jti}")
    return bool(result)
