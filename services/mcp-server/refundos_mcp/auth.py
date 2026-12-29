"""Server-side MCP caller authentication and tenant RLS context resolution."""

from dataclasses import dataclass
from uuid import UUID

from redis.asyncio import Redis
from refundos_api.auth.security import decode_access_token, is_token_revoked
from refundos_api.config import Settings
from refundos_database import Customer, MembershipStatus, User, set_tenant_rls_context
from refundos_tenant_context import TenantContext
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession


class MCPAuthError(Exception):
    """Raised when MCP caller authentication fails."""


class MCPPermissionError(Exception):
    """Raised when an authenticated MCP caller lacks required role or ownership."""


class MCPToolError(Exception):
    """Raised for domain/validation errors inside MCP tool execution."""


@dataclass(frozen=True, slots=True)
class MCPCallerContext:
    """Verified server-side caller identity and tenant scope for an MCP tool call."""

    user_id: UUID
    tenant_id: UUID
    actor_role: str | None
    customer_id: UUID | None
    is_customer_mode: bool

    def to_tenant_context(self, *, correlation_id: str | None = None) -> TenantContext:
        """Convert to a TenantContext contract."""
        return TenantContext(
            tenant_id=self.tenant_id,
            actor_id=self.user_id,
            actor_role=self.actor_role,
            correlation_id=correlation_id,
        )


def _extract_bearer_token(headers: dict[str, str]) -> str:
    lowered = {k.lower(): v for k, v in headers.items()}
    auth_header = lowered.get("authorization", "").strip()
    if not auth_header.lower().startswith("bearer "):
        raise MCPAuthError("Missing or invalid Authorization Bearer token")
    token = auth_header[7:].strip()
    if not token:
        raise MCPAuthError("Empty Bearer token")
    return token


async def authenticate_mcp_request(
    *,
    headers: dict[str, str],
    settings: Settings,
    session: AsyncSession,
    redis_client: Redis,
) -> MCPCallerContext:
    """Authenticate Bearer JWT, check Redis revocation, and bind PostgreSQL RLS.

    - Staff callers use a tenant-scoped JWT (`tid` claim) verified against
      `get_user_membership_for_tenant`.
    - Customer callers without `tid` use `X-Tenant-Slug` header resolved via
      `resolve_active_tenant_by_slug` and matched to their `Customer` record.
    - Never trusts any `tenant_id` or `customer_id` supplied in tool arguments.
    """
    token = _extract_bearer_token(headers)
    try:
        payload = decode_access_token(token, settings)
    except ValueError as exc:
        raise MCPAuthError("Invalid or expired access token") from exc

    if await is_token_revoked(redis_client, payload.jti):
        raise MCPAuthError("Access token has been revoked")

    user = (await session.execute(select(User).where(User.id == payload.sub))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise MCPAuthError("Authenticated user is inactive or missing")

    if payload.tid is not None:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT membership_id, tenant_id, tenant_status, role, status "
                        "FROM get_user_membership_for_tenant(:user_id, :tenant_id)"
                    ),
                    {"user_id": user.id, "tenant_id": payload.tid},
                )
            )
            .mappings()
            .first()
        )
        if (
            row is None
            or row["status"] != MembershipStatus.ACTIVE.value
            or row["tenant_status"] != "active"
        ):
            raise MCPPermissionError("No active membership for the token's tenant")

        tenant_id = UUID(str(row["tenant_id"]))
        await set_tenant_rls_context(session, tenant_id)
        return MCPCallerContext(
            user_id=user.id,
            tenant_id=tenant_id,
            actor_role=str(row["role"]),
            customer_id=None,
            is_customer_mode=False,
        )

    lowered = {k.lower(): v for k, v in headers.items()}
    tenant_slug = lowered.get("x-tenant-slug", "").strip()
    if not tenant_slug:
        raise MCPAuthError("Tenant context required: switch tenant or provide X-Tenant-Slug")

    t_row = (
        (
            await session.execute(
                text("SELECT id FROM resolve_active_tenant_by_slug(:slug)"),
                {"slug": tenant_slug},
            )
        )
        .mappings()
        .first()
    )
    if t_row is None:
        raise MCPPermissionError("Active storefront tenant not found")

    tenant_id = UUID(str(t_row["id"]))
    await set_tenant_rls_context(session, tenant_id)

    customer = (
        await session.execute(select(Customer).where(Customer.email == user.email))
    ).scalar_one_or_none()
    if customer is None:
        raise MCPPermissionError("Customer profile not found for this storefront")

    return MCPCallerContext(
        user_id=user.id,
        tenant_id=tenant_id,
        actor_role=None,
        customer_id=customer.id,
        is_customer_mode=True,
    )
