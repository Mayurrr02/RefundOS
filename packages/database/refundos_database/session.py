"""Async SQLAlchemy engine, session factory, and transaction-local RLS context helpers."""

import time
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

TENANT_RLS_SETTING = "app.current_tenant_id"


def create_async_engine_from_url(
    database_url: str,
    *,
    echo: bool = False,
    pool_size: int = 5,
    max_overflow: int = 10,
) -> AsyncEngine:
    """Create a configured SQLAlchemy 2.x async engine for PostgreSQL."""
    return create_async_engine(
        database_url,
        echo=echo,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session maker bound to the given engine."""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def set_tenant_rls_context(session: AsyncSession, tenant_id: UUID) -> None:
    """Bind tenant_id to the current transaction using PostgreSQL set_config(..., true).

    Using is_local=true scopes the setting to the active transaction so pooled
    connections cannot leak a previous tenant's RLS context.
    """
    await session.execute(
        text("SELECT set_config(:setting_name, :tenant_id, true)"),
        {"setting_name": TENANT_RLS_SETTING, "tenant_id": str(tenant_id)},
    )


async def clear_tenant_rls_context(session: AsyncSession) -> None:
    """Clear the transaction-local tenant RLS setting."""
    await session.execute(
        text("SELECT set_config(:setting_name, '', true)"),
        {"setting_name": TENANT_RLS_SETTING},
    )


async def check_database_health(engine: AsyncEngine) -> tuple[bool, float, str | None]:
    """Execute a lightweight SELECT 1 health check against PostgreSQL."""
    start = time.perf_counter()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return True, latency_ms, None
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return False, latency_ms, str(exc)
