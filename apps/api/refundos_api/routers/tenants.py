"""Tenant onboarding, switching, and membership management endpoints."""

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, status
from refundos_database import (
    AuditLog,
    MembershipRole,
    MembershipStatus,
    RefundPolicy,
    Tenant,
    TenantMembership,
    User,
    set_tenant_rls_context,
)
from refundos_shared_schemas import (
    AddMemberRequest,
    CreateTenantRequest,
    MembershipSummary,
    ReviewerCheckResponse,
    SwitchTenantRequest,
    TenantMemberResponse,
    TenantResponse,
    TenantWithMembershipResponse,
    TokenResponse,
    UpdateMemberRequest,
)
from refundos_tenant_context import TenantContext
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import (
    create_access_token,
    get_current_user,
    get_tenant_session_context,
    require_tenant_roles,
)
from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings, get_db_session
from refundos_api.errors import AppError

router = APIRouter(prefix="/tenants", tags=["tenants"])


@router.post(
    "",
    response_model=TenantWithMembershipResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new tenant business",
)
async def create_tenant(
    payload: CreateTenantRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TenantWithMembershipResponse:
    """Create a new tenant and assign the creating user as its active owner."""
    tenant_id = uuid4()
    membership_id = uuid4()

    try:
        async with session.begin():
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT tenant_id, tenant_name, tenant_slug, tenant_status, "
                            "tenant_created_at, membership_id, membership_role, "
                            "membership_status, membership_created_at "
                            "FROM create_tenant_with_owner("
                            ":tenant_id, :name, :slug, :owner_user_id, :membership_id"
                            ")"
                        ),
                        {
                            "tenant_id": tenant_id,
                            "name": payload.name,
                            "slug": payload.slug,
                            "owner_user_id": user.id,
                            "membership_id": membership_id,
                        },
                    )
                )
                .mappings()
                .one()
            )

            await set_tenant_rls_context(session, tenant_id)
            if payload.store:
                await session.execute(
                    update(Tenant)
                    .where(Tenant.id == tenant_id)
                    .values(settings={"store": payload.store.model_dump()})
                )
            threshold = payload.auto_refund_threshold_minor
            if threshold is None:
                threshold = 0 if payload.store and payload.store.currency != "INR" else 500_000
            await session.execute(
                update(RefundPolicy)
                .where(RefundPolicy.tenant_id == tenant_id, RefundPolicy.version == 1)
                .values(
                    auto_refund_threshold_minor=threshold,
                    require_photo=payload.require_photo,
                    require_video=payload.require_video,
                    return_window_days=payload.return_window_days,
                )
            )

            session.add(
                AuditLog(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    actor_user_id=user.id,
                    action="tenant.created",
                    resource_type="tenant",
                    resource_id=str(tenant_id),
                    details={"slug": payload.slug},
                )
            )
    except IntegrityError as exc:
        raise AppError(
            code="tenant_slug_taken",
            message="A tenant with this slug already exists",
            status_code=status.HTTP_409_CONFLICT,
        ) from exc

    return TenantWithMembershipResponse(
        tenant=TenantResponse(
            store=payload.store,
            id=row["tenant_id"],
            name=row["tenant_name"],
            slug=row["tenant_slug"],
            status=row["tenant_status"],
            created_at=row["tenant_created_at"],
        ),
        membership=MembershipSummary(
            membership_id=row["membership_id"],
            tenant_id=row["tenant_id"],
            tenant_name=row["tenant_name"],
            tenant_slug=row["tenant_slug"],
            tenant_status=row["tenant_status"],
            role=row["membership_role"],
            status=row["membership_status"],
            created_at=row["membership_created_at"],
        ),
    )


@router.get(
    "/memberships",
    response_model=list[MembershipSummary],
    summary="List the authenticated user's tenant memberships",
)
async def list_memberships(
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[MembershipSummary]:
    """Return all tenant memberships belonging to the authenticated user."""
    async with session.begin():
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT membership_id, tenant_id, tenant_name, tenant_slug, "
                        "tenant_status, role, status, created_at "
                        "FROM list_user_memberships(:user_id)"
                    ),
                    {"user_id": user.id},
                )
            )
            .mappings()
            .all()
        )

    return [
        MembershipSummary(
            membership_id=row["membership_id"],
            tenant_id=row["tenant_id"],
            tenant_name=row["tenant_name"],
            tenant_slug=row["tenant_slug"],
            tenant_status=row["tenant_status"],
            role=row["role"],
            status=row["status"],
            created_at=row["created_at"],
        )
        for row in rows
    ]


@router.post(
    "/switch",
    response_model=TokenResponse,
    summary="Switch active tenant and issue a tenant-scoped access token",
)
async def switch_tenant(
    payload: SwitchTenantRequest,
    user: Annotated[User, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    """Validate active membership in the target tenant and issue a tenant-scoped JWT."""
    async with session.begin():
        row = (
            (
                await session.execute(
                    text(
                        "SELECT membership_id, tenant_id, tenant_status, role, status "
                        "FROM get_user_membership_for_tenant(:user_id, :tenant_id)"
                    ),
                    {"user_id": user.id, "tenant_id": payload.tenant_id},
                )
            )
            .mappings()
            .first()
        )

    if row is None or row["status"] != MembershipStatus.ACTIVE.value:
        raise AppError(
            code="forbidden",
            message="Active membership in the target tenant is required",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if row["tenant_status"] != "active":
        raise AppError(
            code="tenant_inactive",
            message="Target tenant is not active",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    token, _jti, expires_in = create_access_token(
        user_id=user.id,
        settings=settings,
        tenant_id=payload.tenant_id,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=expires_in,
        active_tenant_id=payload.tenant_id,
    )


@router.get(
    "/current",
    response_model=TenantResponse,
    summary="Get the active tenant details",
)
async def get_current_tenant(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(get_tenant_session_context),
    ],
) -> TenantResponse:
    """Return details for the authenticated user's active tenant."""
    tenant_ctx, session = ctx_and_session
    result = await session.execute(select(Tenant).where(Tenant.id == tenant_ctx.tenant_id))
    tenant = result.scalar_one()
    return TenantResponse(
        store=tenant.settings.get("store"),
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        status=tenant.status,
        created_at=tenant.created_at,
    )


@router.get(
    "/current/members",
    response_model=list[TenantMemberResponse],
    summary="List members of the active tenant",
)
async def list_current_tenant_members(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(MembershipRole.OWNER.value, MembershipRole.ADMIN.value)),
    ],
) -> list[TenantMemberResponse]:
    """List memberships for the active tenant under PostgreSQL RLS."""
    _tenant_ctx, session = ctx_and_session
    result = await session.execute(
        select(TenantMembership).order_by(TenantMembership.created_at.asc())
    )
    members = result.scalars().all()
    return [
        TenantMemberResponse(
            id=m.id,
            tenant_id=m.tenant_id,
            user_id=m.user_id,
            role=m.role,
            status=m.status,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )
        for m in members
    ]


@router.post(
    "/current/members",
    response_model=TenantMemberResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an existing user to the active tenant",
)
async def add_current_tenant_member(
    payload: AddMemberRequest,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(MembershipRole.OWNER.value, MembershipRole.ADMIN.value)),
    ],
) -> TenantMemberResponse:
    """Add a user to the active tenant, enforcing single-active-owner and RBAC rules."""
    tenant_ctx, session = ctx_and_session

    if payload.role == MembershipRole.OWNER.value:
        raise AppError(
            code="single_owner_violation",
            message="Cannot add a second owner directly; transfer ownership instead",
            status_code=status.HTTP_409_CONFLICT,
        )
    if (
        tenant_ctx.actor_role == MembershipRole.ADMIN.value
        and payload.role == MembershipRole.ADMIN.value
    ):
        raise AppError(
            code="forbidden",
            message="Only tenant owners can grant admin role",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    user_result = await session.execute(select(User).where(User.email == payload.email))
    target_user = user_result.scalar_one_or_none()
    if target_user is None or not target_user.is_active:
        raise AppError(
            code="user_not_found",
            message="Target user does not exist or is inactive",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    existing_result = await session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_ctx.tenant_id,
            TenantMembership.user_id == target_user.id,
        )
    )
    if existing_result.scalar_one_or_none() is not None:
        raise AppError(
            code="membership_exists",
            message="User is already a member of this tenant",
            status_code=status.HTTP_409_CONFLICT,
        )

    membership = TenantMembership(
        id=uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        user_id=target_user.id,
        role=payload.role,
        status=MembershipStatus.ACTIVE.value,
    )
    session.add(membership)
    session.add(
        AuditLog(
            id=uuid4(),
            tenant_id=tenant_ctx.tenant_id,
            actor_user_id=tenant_ctx.actor_id,
            action="tenant.member_added",
            resource_type="tenant_membership",
            resource_id=str(membership.id),
            details={"target_user_id": str(target_user.id), "role": payload.role},
        )
    )
    await session.flush()
    await session.refresh(membership)

    return TenantMemberResponse(
        id=membership.id,
        tenant_id=membership.tenant_id,
        user_id=membership.user_id,
        role=membership.role,
        status=membership.status,
        created_at=membership.created_at,
        updated_at=membership.updated_at,
    )


@router.patch(
    "/current/members/{membership_id}",
    response_model=TenantMemberResponse,
    summary="Update a tenant member's role or status",
)
async def update_current_tenant_member(
    membership_id: UUID,
    payload: UpdateMemberRequest,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(MembershipRole.OWNER.value, MembershipRole.ADMIN.value)),
    ],
) -> TenantMemberResponse:
    """Update a tenant member's role or status with owner protection rules."""
    tenant_ctx, session = ctx_and_session

    result = await session.execute(
        select(TenantMembership).where(
            TenantMembership.id == membership_id,
            TenantMembership.tenant_id == tenant_ctx.tenant_id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        raise AppError(
            code="membership_not_found",
            message="Membership not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    if (
        tenant_ctx.actor_role == MembershipRole.ADMIN.value
        and membership.role == MembershipRole.OWNER.value
    ):
        raise AppError(
            code="forbidden",
            message="Admins cannot modify a tenant owner",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    new_role = payload.role or membership.role
    new_status = payload.status or membership.status

    if (
        membership.role == MembershipRole.OWNER.value
        and membership.status == MembershipStatus.ACTIVE.value
        and (new_role != MembershipRole.OWNER.value or new_status != MembershipStatus.ACTIVE.value)
    ):
        raise AppError(
            code="cannot_remove_sole_owner",
            message="Cannot demote or suspend the active tenant owner",
            status_code=status.HTTP_409_CONFLICT,
        )

    if new_role == MembershipRole.OWNER.value and membership.role != MembershipRole.OWNER.value:
        raise AppError(
            code="single_owner_violation",
            message="Cannot promote a member to a second active owner",
            status_code=status.HTTP_409_CONFLICT,
        )

    membership.role = new_role
    membership.status = new_status
    session.add(
        AuditLog(
            id=uuid4(),
            tenant_id=tenant_ctx.tenant_id,
            actor_user_id=tenant_ctx.actor_id,
            action="tenant.member_updated",
            resource_type="tenant_membership",
            resource_id=str(membership.id),
            details={"role": new_role, "status": new_status},
        )
    )
    await session.flush()
    await session.refresh(membership)

    return TenantMemberResponse(
        id=membership.id,
        tenant_id=membership.tenant_id,
        user_id=membership.user_id,
        role=membership.role,
        status=membership.status,
        created_at=membership.created_at,
        updated_at=membership.updated_at,
    )


@router.get(
    "/current/reviewer-check",
    response_model=ReviewerCheckResponse,
    summary="Verify reviewer-scoped access in the active tenant",
)
async def reviewer_check(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(
            require_tenant_roles(
                MembershipRole.REFUND_REVIEWER.value,
                MembershipRole.ADMIN.value,
                MembershipRole.OWNER.value,
            )
        ),
    ],
) -> ReviewerCheckResponse:
    """Confirm the caller holds a reviewer-capable role in the active tenant."""
    tenant_ctx, _session = ctx_and_session
    assert tenant_ctx.actor_id is not None
    assert tenant_ctx.actor_role is not None
    return ReviewerCheckResponse(
        tenant_id=tenant_ctx.tenant_id,
        user_id=tenant_ctx.actor_id,
        role=tenant_ctx.actor_role,
        status=MembershipStatus.ACTIVE.value,
    )
