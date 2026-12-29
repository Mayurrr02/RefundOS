"""FastAPI dependency providers backed by application state."""

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from refundos_api.config import Settings
from refundos_api.payments import PaymentProviderAdapter, RazorpayTestAdapter
from refundos_api.payments.demo import DemoPaymentAdapter


def get_app_settings(request: Request) -> Settings:
    """Return the Settings instance attached to app.state."""
    return request.app.state.settings  # type: ignore[no-any-return]


def get_db_engine(request: Request) -> AsyncEngine:
    """Return the SQLAlchemy AsyncEngine attached to app.state."""
    return request.app.state.db_engine  # type: ignore[no-any-return]


def get_redis_client(request: Request) -> Redis:
    """Return the async Redis client attached to app.state."""
    return request.app.state.redis_client  # type: ignore[no-any-return]


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """Yield an AsyncSession from the application session factory."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def get_payment_adapter(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> PaymentProviderAdapter:
    """Provide the configured test-mode payment provider adapter."""
    if settings.payment_provider == "demo":
        return DemoPaymentAdapter()
    key_secret = (
        settings.razorpay_key_secret.get_secret_value() if settings.razorpay_key_secret else ""
    )
    webhook_secret = (
        settings.razorpay_webhook_secret.get_secret_value()
        if settings.razorpay_webhook_secret
        else ""
    )
    return RazorpayTestAdapter(
        key_id=settings.razorpay_key_id,
        key_secret=key_secret,
        webhook_secret=webhook_secret,
    )
