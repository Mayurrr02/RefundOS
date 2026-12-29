"""Tenant identity and request-scoped context propagation contracts."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class TenantContextError(RuntimeError):
    """Base error for tenant context violations."""


class MissingTenantContextError(TenantContextError):
    """Raised when an operation requires a bound tenant context but none is active."""


class TenantContext(BaseModel):
    """Verified server-side tenant and actor identity for the current operation."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    actor_id: UUID | None = None
    actor_role: str | None = None
    membership_id: UUID | None = None
    is_platform_admin: bool = False
    correlation_id: str | None = None


_current_tenant_context: ContextVar[TenantContext | None] = ContextVar(
    "refundos_current_tenant_context",
    default=None,
)


def get_current_tenant() -> TenantContext | None:
    """Return the active TenantContext for the current async/thread context, if any."""
    return _current_tenant_context.get()


def require_current_tenant() -> TenantContext:
    """Return the active TenantContext or raise MissingTenantContextError."""
    ctx = _current_tenant_context.get()
    if ctx is None:
        raise MissingTenantContextError("No tenant context is bound to the current execution.")
    return ctx


def set_current_tenant(context: TenantContext) -> Token[TenantContext | None]:
    """Bind a TenantContext to the current execution and return a reset token."""
    return _current_tenant_context.set(context)


def reset_current_tenant(token: Token[TenantContext | None]) -> None:
    """Restore the previous TenantContext using the token returned by set_current_tenant."""
    _current_tenant_context.reset(token)


@contextmanager
def tenant_context_scope(context: TenantContext) -> Iterator[TenantContext]:
    """Context manager that binds a TenantContext and guarantees cleanup on exit."""
    token = set_current_tenant(context)
    try:
        yield context
    finally:
        reset_current_tenant(token)
