"""FastAPI application factory and lifespan management for RefundOS API."""

import hmac
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from refundos_database import (
    check_database_health,
    create_async_engine_from_url,
    create_session_factory,
)

from refundos_api.config import Settings, get_settings
from refundos_api.errors import register_exception_handlers
from refundos_api.logging import CorrelationIdMiddleware, configure_logging
from refundos_api.metrics import metrics_registry
from refundos_api.redis import check_redis_health, close_redis_client, create_redis_client
from refundos_api.routers import health_router, v1_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Initialize and verify DB/Redis connections on startup; close them on shutdown."""
    settings: Settings = app.state.settings

    db_engine = create_async_engine_from_url(
        settings.database_url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )
    session_factory = create_session_factory(db_engine)
    redis_client = create_redis_client(settings.redis_url)

    app.state.db_engine = db_engine
    app.state.session_factory = session_factory
    app.state.redis_client = redis_client

    db_ok, db_latency, db_err = await check_database_health(db_engine)
    if db_ok:
        logger.info(
            "PostgreSQL startup check passed",
            extra={"extra_fields": {"latency_ms": db_latency}},
        )
    else:
        logger.warning(
            "PostgreSQL startup check failed",
            extra={"extra_fields": {"latency_ms": db_latency, "error": db_err}},
        )

    redis_ok, redis_latency, redis_err = await check_redis_health(redis_client)
    if redis_ok:
        logger.info(
            "Redis startup check passed",
            extra={"extra_fields": {"latency_ms": redis_latency}},
        )
    else:
        logger.warning(
            "Redis startup check failed",
            extra={"extra_fields": {"latency_ms": redis_latency, "error": redis_err}},
        )

    try:
        yield
    finally:
        await close_redis_client(redis_client)
        await db_engine.dispose()
        logger.info("RefundOS API shutdown complete")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    app.add_middleware(CorrelationIdMiddleware)

    if resolved_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(v1_router, prefix=resolved_settings.api_v1_prefix)

    @app.middleware("http")
    async def record_http_metrics(request: Request, call_next: object) -> Response:
        start = time.perf_counter()
        response: Response = await call_next(request)  # type: ignore[operator]
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        metrics_registry.inc("http_requests_total")
        metrics_registry.observe_latency("http_request", elapsed_ms)
        if response.status_code >= 500:
            metrics_registry.inc("http_5xx_total")
        return response

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics(request: Request) -> Response:
        """Expose Prometheus text-format operational metrics (protected outside local dev)."""
        configured_token = (
            resolved_settings.metrics_auth_token.get_secret_value()
            if resolved_settings.metrics_auth_token is not None
            else None
        )
        if configured_token:
            auth_header = request.headers.get("authorization", "").strip()
            if not auth_header.lower().startswith("bearer "):
                return Response(
                    content="Unauthorized",
                    status_code=status.HTTP_401_UNAUTHORIZED,
                )
            supplied = auth_header[7:].strip()
            if not hmac.compare_digest(supplied, configured_token):
                return Response(
                    content="Forbidden",
                    status_code=status.HTTP_403_FORBIDDEN,
                )
        elif resolved_settings.environment in {"staging", "production"}:
            return Response(
                content="Metrics access disabled without METRICS_AUTH_TOKEN",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        return Response(
            content=metrics_registry.render_prometheus(),
            media_type="text/plain; version=0.0.4",
        )

    return app


def get_app() -> FastAPI:
    """Zero-argument app factory for ASGI servers (uvicorn --factory)."""
    return create_app()
