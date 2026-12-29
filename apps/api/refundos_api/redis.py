"""Async Redis client management and health check helpers."""

import time
from typing import cast

from redis.asyncio import Redis


def create_redis_client(redis_url: str) -> Redis:
    """Create an async Redis client from a connection URL."""
    return cast(Redis, Redis.from_url(redis_url, encoding="utf-8", decode_responses=True))


async def check_redis_health(client: Redis) -> tuple[bool, float, str | None]:
    """Execute a PING health check against Redis."""
    start = time.perf_counter()
    try:
        pong = await client.ping()
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        if not pong:
            return False, latency_ms, "Redis PING returned falsy response"
        return True, latency_ms, None
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return False, latency_ms, str(exc)


async def close_redis_client(client: Redis) -> None:
    """Gracefully close the async Redis client."""
    await client.aclose()
