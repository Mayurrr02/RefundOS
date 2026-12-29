"""Tenant-scoped order visibility endpoints for owner, admin, and refund_reviewer."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from refundos_database import MembershipRole, Order
from refundos_shared_schemas import OrderResponse
from refundos_tenant_context import TenantContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import require_tenant_roles
from refundos_api.errors import AppError
from refundos_api.routers.commerce_helpers import load_order_response, load_orders_for_scope

router = APIRouter(prefix="/orders", tags=["orders"])

_ORDER_READ_ROLES = (
    MembershipRole.OWNER.value,
    MembershipRole.ADMIN.value,
    MembershipRole.REFUND_REVIEWER.value,
)


@router.get(
    "",
    response_model=list[OrderResponse],
    summary="List orders in the active tenant",
)
async def list_tenant_orders(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_ORDER_READ_ROLES)),
    ],
) -> list[OrderResponse]:
    """List all orders for the active tenant under PostgreSQL RLS."""
    _tenant_ctx, session = ctx_and_session
    return await load_orders_for_scope(session)


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Get order details in the active tenant",
)
async def get_tenant_order(
    order_id: UUID,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_ORDER_READ_ROLES)),
    ],
) -> OrderResponse:
    """Fetch an order with its items and payment attempts within the active tenant."""
    _tenant_ctx, session = ctx_and_session
    order = (await session.execute(select(Order).where(Order.id == order_id))).scalar_one_or_none()
    if order is None:
        raise AppError(
            code="order_not_found",
            message="Order not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await load_order_response(session, order)
