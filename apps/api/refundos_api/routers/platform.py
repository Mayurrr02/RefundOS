"""Platform super-admin endpoints with mandatory audit logging."""

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends
from refundos_database import User
from refundos_shared_schemas import TenantResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import require_platform_admin
from refundos_api.dependencies import get_db_session

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get(
    "/tenants",
    response_model=list[TenantResponse],
    summary="List all platform tenants (platform super-admin only)",
)
async def list_all_tenants(
    admin_user: Annotated[User, Depends(require_platform_admin)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[TenantResponse]:
    """List all tenants for a platform super-admin and record an audit log entry."""
    async with session.begin():
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT id, name, slug, status, created_at "
                        "FROM list_platform_tenants(:actor_user_id)"
                    ),
                    {"actor_user_id": admin_user.id},
                )
            )
            .mappings()
            .all()
        )

        await session.execute(
            text(
                "SELECT write_platform_audit_log("
                ":id, :actor_user_id, :action, :resource_type, "
                ":resource_id, CAST(:details AS jsonb)"
                ")"
            ),
            {
                "id": uuid4(),
                "actor_user_id": admin_user.id,
                "action": "platform.tenants.listed",
                "resource_type": "tenant",
                "resource_id": None,
                "details": f'{{"count": {len(rows)}}}',
            },
        )

    return [
        TenantResponse(
            id=row["id"],
            name=row["name"],
            slug=row["slug"],
            status=row["status"],
            created_at=row["created_at"],
        )
        for row in rows
    ]
