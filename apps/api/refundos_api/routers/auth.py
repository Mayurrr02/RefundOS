"""Authentication endpoints: register, login, logout, and current user."""

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from refundos_database import AuditLog, User
from refundos_shared_schemas import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import (
    AuthenticatedUser,
    create_access_token,
    get_current_auth,
    hash_password,
    revoke_token,
    verify_password,
)
from refundos_api.auth.rate_limit import check_auth_rate_limit
from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings, get_db_session, get_redis_client
from refundos_api.errors import AppError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
    dependencies=[Depends(check_auth_rate_limit)],
)
async def register(
    payload: RegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> UserResponse:
    """Create a new user with an Argon2id-hashed password."""
    user = User(
        id=uuid4(),
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        is_platform_admin=False,
        is_active=True,
    )
    try:
        async with session.begin():
            existing = await session.execute(select(User.id).where(User.email == payload.email))
            if existing.scalar_one_or_none() is not None:
                raise AppError(
                    code="email_already_registered",
                    message="An account with this email already exists",
                    status_code=status.HTTP_409_CONFLICT,
                )
            session.add(user)
            await session.flush()
            await session.refresh(user)
    except IntegrityError as exc:
        raise AppError(
            code="email_already_registered",
            message="An account with this email already exists",
            status_code=status.HTTP_409_CONFLICT,
        ) from exc

    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_platform_admin=user.is_platform_admin,
        is_active=user.is_active,
        active_tenant_id=None,
        created_at=user.created_at,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate and issue an access token",
    dependencies=[Depends(check_auth_rate_limit)],
)
async def login(
    payload: LoginRequest,
    settings: Annotated[Settings, Depends(get_app_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    """Verify email and password; never disclose whether the email exists."""
    async with session.begin():
        result = await session.execute(select(User).where(User.email == payload.email))
        user = result.scalar_one_or_none()

    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        raise AppError(
            code="invalid_credentials",
            message="Invalid email or password",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    token, _jti, expires_in = create_access_token(user_id=user.id, settings=settings)

    # Record login audit event via platform audit function (pre-tenant)
    async with session.begin():
        await session.execute(
            text(
                "SELECT write_platform_audit_log("
                ":id, :actor_user_id, :action, :resource_type, "
                ":resource_id, CAST(:details AS jsonb)"
                ")"
            ),
            {
                "id": uuid4(),
                "actor_user_id": user.id,
                "action": "auth.login",
                "resource_type": "user",
                "resource_id": str(user.id),
                "details": "{}",
            },
        )
        _ = AuditLog  # keep model referenced for audit schema consistency

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=expires_in,
        active_tenant_id=None,
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the current access token",
)
async def logout(
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
    redis_client: Annotated[Redis, Depends(get_redis_client)],
) -> Response:
    """Revoke the current JWT in Redis until its expiration."""
    await revoke_token(redis_client, auth.token.jti, auth.token.exp)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get the authenticated user profile",
)
async def me(
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
) -> UserResponse:
    """Return the authenticated user's profile and active tenant ID, if any."""
    user = auth.user
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_platform_admin=user.is_platform_admin,
        is_active=user.is_active,
        active_tenant_id=auth.token.tid,
        created_at=user.created_at,
    )
