"""Redis-backed atomic rate limiting for authentication endpoints."""

import hashlib
import json
import logging
from typing import Annotated

from fastapi import Depends, Request, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings, get_redis_client
from refundos_api.errors import AppError

logger = logging.getLogger(__name__)

# Atomic fixed-window counter: increments key and sets TTL on first hit.
_RATE_LIMIT_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then
    ttl = tonumber(ARGV[1])
    redis.call('EXPIRE', KEYS[1], ttl)
end
return {current, ttl}
"""


def _extract_client_ip(request: Request) -> str:
    # Uvicorn applies forwarded headers only for configured trusted proxies.
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


async def _extract_email_hash(request: Request) -> str | None:
    try:
        raw_body = await request.body()
    except Exception:
        return None
    if not raw_body:
        return None
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    raw_email = payload.get("email")
    if not isinstance(raw_email, str):
        return None
    normalized = raw_email.strip().lower()
    if not normalized:
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


async def _consume_bucket(
    redis_client: Redis,
    *,
    key: str,
    window_seconds: int,
    max_attempts: int,
) -> None:
    result = await redis_client.eval(_RATE_LIMIT_LUA, 1, key, str(window_seconds))  # type: ignore[misc]
    count = int(result[0])
    ttl = int(result[1])
    if count > max_attempts:
        raise AppError(
            code="rate_limit_exceeded",
            message="Too many authentication attempts. Please try again later.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            details={"retry_after_seconds": max(1, ttl)},
        )


async def check_auth_rate_limit(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> None:
    """Enforce atomic Redis rate limits by client IP and normalized email hash.

    Fails closed (HTTP 503) if Redis is unavailable so brute-force attempts
    cannot bypass rate limiting during a cache outage.
    """
    if not settings.auth_rate_limit_enabled:
        return

    endpoint = request.url.path
    client_ip = _extract_client_ip(request)
    email_hash = await _extract_email_hash(request)
    window = settings.auth_rate_limit_window_seconds

    try:
        await _consume_bucket(
            redis_client,
            key=f"auth:rl:ip:{endpoint}:{client_ip}",
            window_seconds=window,
            max_attempts=settings.auth_rate_limit_ip_max_attempts,
        )
        if email_hash is not None:
            await _consume_bucket(
                redis_client,
                key=f"auth:rl:email:{endpoint}:{email_hash}",
                window_seconds=window,
                max_attempts=settings.auth_rate_limit_email_max_attempts,
            )
    except AppError:
        raise
    except (RedisError, OSError, RuntimeError) as exc:
        logger.error(
            "Authentication rate limiter failed because Redis is unavailable",
            extra={"extra_fields": {"endpoint": endpoint}},
        )
        raise AppError(
            code="auth_rate_limiter_unavailable",
            message="Authentication service temporarily unavailable",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc
