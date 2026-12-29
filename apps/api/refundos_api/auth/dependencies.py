"""FastAPI authentication, RBAC, and transaction-local tenant RLS dependencies."""

from collections.abc import AsyncGenerator, Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from refundos_database import User, set_tenant_rls_context
from refundos_tenant_context import TenantContext, tenant_context_scope
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth.security import TokenPayload, decode_access_token, is_token_revoked
from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings, get_db_session, get_redis_client
from refundos_api.errors import AppError
from refundos_api.logging import get_correlation_id

_bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(message: str = "Invalid or expired credentials") -> AppError:
    return AppError(
        code="unauthorized",
        message=message,
        status_code=status.HTTP_401_UNAUTHORIZED,
    )


def _forbidden(message: str = "Insufficient permissions") -> AppError:
    return AppError(
        code="forbidden",
        message=message,
        status_code=status.HTTP_403_FORBIDDEN,
    )


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Authenticated user paired with the validated JWT payload."""

    user: User
    token: TokenPayload


async def get_current_auth(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthenticatedUser:
    """Validate Bearer JWT, check Redis revocation, and load active User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    try:
        token_payload = decode_access_token(credentials.credentials, settings)
    except ValueError as exc:
        raise _unauthorized() from exc

    if await is_token_revoked(redis_client, token_payload.jti):
        raise _unauthorized()

    async with session.begin():
        result = await session.execute(select(User).where(User.id == token_payload.sub))
        user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise _unauthorized()

    return AuthenticatedUser(user=user, token=token_payload)


async def get_current_user(
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
) -> User:
    """Return the authenticated active User."""
    return auth.user


async def get_tenant_session_context(
    request: Request,
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncGenerator[tuple[TenantContext, AsyncSession], None]:
    """Validate active tenant membership from JWT `tid` and bind PostgreSQL RLS context.

    Never trusts client-supplied tenant_id headers or body parameters.
    """
    _ = request
    tid = auth.token.tid
    if tid is None:
        raise _forbidden("Active tenant context is required; switch into a tenant first")

    async with session.begin():
        row = (
            (
                await session.execute(
                    text(
                        "SELECT membership_id, tenant_id, tenant_status, role, status "
                        "FROM get_user_membership_for_tenant(:user_id, :tenant_id)"
                    ),
                    {"user_id": auth.user.id, "tenant_id": tid},
                )
            )
            .mappings()
            .first()
        )

        if row is None or row["status"] != "active" or row["tenant_status"] != "active":
            raise _forbidden("No active membership for the requested tenant")

        await set_tenant_rls_context(session, UUID(str(row["tenant_id"])))

        tenant_ctx = TenantContext(
            tenant_id=UUID(str(row["tenant_id"])),
            actor_id=auth.user.id,
            actor_role=str(row["role"]),
            membership_id=UUID(str(row["membership_id"])),
            is_platform_admin=auth.user.is_platform_admin,
            correlation_id=get_correlation_id(),
        )
        with tenant_context_scope(tenant_ctx):
            yield tenant_ctx, session


def require_tenant_roles(
    *allowed_roles: str,
) -> Callable[..., Coroutine[Any, Any, tuple[TenantContext, AsyncSession]]]:
    """Dependency factory enforcing that the active tenant membership has an allowed role."""

    async def _dependency(
        ctx_and_session: Annotated[
            tuple[TenantContext, AsyncSession],
            Depends(get_tenant_session_context),
        ],
    ) -> tuple[TenantContext, AsyncSession]:
        tenant_ctx, _ = ctx_and_session
        if tenant_ctx.actor_role not in allowed_roles:
            raise _forbidden("Insufficient tenant role permissions")
        return ctx_and_session

    return _dependency


async def require_platform_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Require platform super-admin privileges."""
    if not user.is_platform_admin:
        raise _forbidden("Platform admin privileges required")
    return user
