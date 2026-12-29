"""Health and readiness endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from refundos_database import check_database_health
from refundos_shared_schemas import (
    DependencyHealth,
    HealthResponse,
    HealthStatus,
    ReadinessResponse,
)
from sqlalchemy.ext.asyncio import AsyncEngine

from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings, get_db_engine, get_redis_client
from refundos_api.redis import check_redis_health

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness probe",
)
async def liveness(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> HealthResponse:
    """Return basic liveness status without external dependency checks."""
    return HealthResponse(
        status=HealthStatus.OK,
        service=settings.app_name,
        version=settings.app_version,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
)
async def readiness(
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    db_engine: Annotated[AsyncEngine, Depends(get_db_engine)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> ReadinessResponse:
    """Verify PostgreSQL and Redis connectivity before serving traffic."""
    db_ok, db_latency_ms, db_error = await check_database_health(db_engine)
    redis_ok, redis_latency_ms, redis_error = await check_redis_health(redis_client)

    dependencies = {
        "postgresql": DependencyHealth(
            status=HealthStatus.OK if db_ok else HealthStatus.UNAVAILABLE,
            latency_ms=db_latency_ms,
            detail=db_error,
        ),
        "redis": DependencyHealth(
            status=HealthStatus.OK if redis_ok else HealthStatus.UNAVAILABLE,
            latency_ms=redis_latency_ms,
            detail=redis_error,
        ),
    }

    overall_ok = db_ok and redis_ok
    if not overall_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status=HealthStatus.OK if overall_ok else HealthStatus.UNAVAILABLE,
        service=settings.app_name,
        version=settings.app_version,
        dependencies=dependencies,
    )
