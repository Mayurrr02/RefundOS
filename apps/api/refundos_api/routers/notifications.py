"""In-app notification, preference, and outbox dispatch endpoints."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, status
from refundos_database import (
    InAppNotification,
    MembershipRole,
    NotificationPreference,
    set_tenant_rls_context,
)
from refundos_shared_schemas import (
    InAppNotificationResponse,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdateRequest,
    OutboxDispatchResponse,
)
from refundos_tenant_context import TenantContext
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import AuthenticatedUser, get_current_auth, require_tenant_roles
from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings, get_db_session
from refundos_api.errors import AppError
from refundos_api.services import process_notification_outbox
from refundos_api.services.notifications import get_email_transport

router = APIRouter(prefix="/notifications", tags=["notifications"])
admin_dispatch_router = APIRouter(prefix="/operations/notifications", tags=["operations"])


async def _resolve_user_tenant_id(
    auth: AuthenticatedUser,
    session: AsyncSession,
    x_tenant_slug: str | None,
) -> UUID:
    """Resolve tenant_id from validated JWT tid or active storefront X-Tenant-Slug."""
    if auth.token.tid is not None:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT tenant_id, tenant_status, status "
                        "FROM get_user_membership_for_tenant(:user_id, :tenant_id)"
                    ),
                    {"user_id": auth.user.id, "tenant_id": auth.token.tid},
                )
            )
            .mappings()
            .first()
        )
        if row is None or row["status"] != "active" or row["tenant_status"] != "active":
            raise AppError(
                code="forbidden",
                message="No active membership for tenant",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return UUID(str(row["tenant_id"]))

    if x_tenant_slug and x_tenant_slug.strip():
        t_row = (
            (
                await session.execute(
                    text("SELECT id FROM resolve_active_tenant_by_slug(:slug)"),
                    {"slug": x_tenant_slug.strip()},
                )
            )
            .mappings()
            .first()
        )
        if t_row is None:
            raise AppError(
                code="tenant_not_found",
                message="Active tenant not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return UUID(str(t_row["id"]))

    raise AppError(
        code="tenant_context_required",
        message="Switch into a tenant or provide X-Tenant-Slug header",
        status_code=status.HTTP_403_FORBIDDEN,
    )


@router.get(
    "",
    response_model=list[InAppNotificationResponse],
    summary="List in-app notifications for the authenticated user",
)
async def list_notifications(
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_tenant_slug: Annotated[str | None, Header()] = None,
) -> list[InAppNotificationResponse]:
    """List delivered in-app notifications for the caller in the resolved tenant."""
    async with session.begin():
        tenant_id = await _resolve_user_tenant_id(auth, session, x_tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        rows = (
            (
                await session.execute(
                    select(InAppNotification)
                    .where(InAppNotification.user_id == auth.user.id)
                    .order_by(InAppNotification.created_at.desc())
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
        return [
            InAppNotificationResponse(
                id=n.id,
                tenant_id=n.tenant_id,
                user_id=n.user_id,
                event_type=n.event_type,
                title=n.title,
                body=n.body,
                resource_type=n.resource_type,
                resource_id=n.resource_id,
                is_read=n.is_read,
                read_at=n.read_at,
                created_at=n.created_at,
            )
            for n in rows
        ]


@router.post(
    "/{notification_id}/read",
    response_model=InAppNotificationResponse,
    summary="Mark an in-app notification as read",
)
async def mark_notification_read(
    notification_id: UUID,
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_tenant_slug: Annotated[str | None, Header()] = None,
) -> InAppNotificationResponse:
    """Mark an in-app notification owned by the caller as read."""
    async with session.begin():
        tenant_id = await _resolve_user_tenant_id(auth, session, x_tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        notif = (
            await session.execute(
                select(InAppNotification).where(
                    InAppNotification.id == notification_id,
                    InAppNotification.user_id == auth.user.id,
                )
            )
        ).scalar_one_or_none()
        if notif is None:
            raise AppError(
                code="notification_not_found",
                message="Notification not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if not notif.is_read:
            notif.is_read = True
            notif.read_at = datetime.now(UTC)
            await session.flush()
            await session.refresh(notif)

        return InAppNotificationResponse(
            id=notif.id,
            tenant_id=notif.tenant_id,
            user_id=notif.user_id,
            event_type=notif.event_type,
            title=notif.title,
            body=notif.body,
            resource_type=notif.resource_type,
            resource_id=notif.resource_id,
            is_read=notif.is_read,
            read_at=notif.read_at,
            created_at=notif.created_at,
        )


@router.get(
    "/preferences",
    response_model=NotificationPreferenceResponse,
    summary="Get notification preferences for the authenticated user",
)
async def get_notification_preferences(
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_tenant_slug: Annotated[str | None, Header()] = None,
) -> NotificationPreferenceResponse:
    """Return the caller's notification preferences in the resolved tenant."""
    async with session.begin():
        tenant_id = await _resolve_user_tenant_id(auth, session, x_tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        pref = (
            await session.execute(
                select(NotificationPreference).where(NotificationPreference.user_id == auth.user.id)
            )
        ).scalar_one_or_none()
        return NotificationPreferenceResponse(
            tenant_id=tenant_id,
            user_id=auth.user.id,
            in_app_enabled=pref.in_app_enabled if pref else True,
            email_enabled=pref.email_enabled if pref else True,
        )


@router.put(
    "/preferences",
    response_model=NotificationPreferenceResponse,
    summary="Update notification preferences for the authenticated user",
)
async def update_notification_preferences(
    payload: NotificationPreferenceUpdateRequest,
    auth: Annotated[AuthenticatedUser, Depends(get_current_auth)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_tenant_slug: Annotated[str | None, Header()] = None,
) -> NotificationPreferenceResponse:
    """Create or update the caller's notification preferences in the resolved tenant."""
    async with session.begin():
        tenant_id = await _resolve_user_tenant_id(auth, session, x_tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        pref = (
            await session.execute(
                select(NotificationPreference).where(NotificationPreference.user_id == auth.user.id)
            )
        ).scalar_one_or_none()
        if pref is None:
            pref = NotificationPreference(
                id=uuid4(),
                tenant_id=tenant_id,
                user_id=auth.user.id,
                in_app_enabled=payload.in_app_enabled,
                email_enabled=payload.email_enabled,
            )
            session.add(pref)
        else:
            pref.in_app_enabled = payload.in_app_enabled
            pref.email_enabled = payload.email_enabled
        await session.flush()
        return NotificationPreferenceResponse(
            tenant_id=tenant_id,
            user_id=auth.user.id,
            in_app_enabled=pref.in_app_enabled,
            email_enabled=pref.email_enabled,
        )


@admin_dispatch_router.post(
    "/dispatch",
    response_model=OutboxDispatchResponse,
    summary="Dispatch pending notification outbox entries for the active tenant",
)
async def dispatch_tenant_notifications(
    settings: Annotated[Settings, Depends(get_app_settings)],
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(MembershipRole.OWNER.value, MembershipRole.ADMIN.value)),
    ],
) -> OutboxDispatchResponse:
    """Run one batch of outbox notification delivery for the active tenant."""
    tenant_ctx, session = ctx_and_session
    return await process_notification_outbox(
        session, tenant_id=tenant_ctx.tenant_id, email_transport=get_email_transport(settings)
    )
