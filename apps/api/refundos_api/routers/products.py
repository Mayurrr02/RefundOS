"""Tenant-scoped product catalog management endpoints (owner/admin)."""

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, status
from refundos_database import AuditLog, MembershipRole, Product, Tenant
from refundos_shared_schemas import ProductCreateRequest, ProductResponse, ProductUpdateRequest
from refundos_tenant_context import TenantContext
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import require_tenant_roles
from refundos_api.errors import AppError
from refundos_api.routers.commerce_helpers import serialize_product

router = APIRouter(prefix="/products", tags=["products"])

_MANAGE_ROLES = (MembershipRole.OWNER.value, MembershipRole.ADMIN.value)


@router.get(
    "",
    response_model=list[ProductResponse],
    summary="List products in the active tenant",
)
async def list_products(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_MANAGE_ROLES)),
    ],
) -> list[ProductResponse]:
    """List all products (active and inactive) for the active tenant."""
    _tenant_ctx, session = ctx_and_session
    result = await session.execute(select(Product).order_by(Product.created_at.desc()))
    return [serialize_product(p) for p in result.scalars().all()]


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a product in the active tenant",
)
async def create_product(
    payload: ProductCreateRequest,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_MANAGE_ROLES)),
    ],
) -> ProductResponse:
    """Create a new product in the active tenant catalog."""
    tenant_ctx, session = ctx_and_session
    settings = await session.scalar(
        select(Tenant.settings).where(Tenant.id == tenant_ctx.tenant_id)
    )
    store = (settings or {}).get("store")
    if store and store["currency"] != payload.currency:
        raise AppError(
            code="currency_mismatch", message="Use the configured store currency", status_code=422
        )
    product = Product(
        id=uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        name=payload.name.strip(),
        slug=payload.slug,
        description=payload.description,
        sku=payload.sku,
        price_minor=payload.price_minor,
        currency=payload.currency,
        stock_quantity=payload.stock_quantity,
        is_active=payload.is_active,
        metadata_=dict(payload.metadata),
    )
    try:
        session.add(product)
        session.add(
            AuditLog(
                id=uuid4(),
                tenant_id=tenant_ctx.tenant_id,
                actor_user_id=tenant_ctx.actor_id,
                action="product.created",
                resource_type="product",
                resource_id=str(product.id),
                details={"slug": product.slug, "price_minor": product.price_minor},
            )
        )
        await session.flush()
        await session.refresh(product)
    except IntegrityError as exc:
        raise AppError(
            code="product_conflict",
            message="A product with this slug or SKU already exists in this tenant",
            status_code=status.HTTP_409_CONFLICT,
        ) from exc
    return serialize_product(product)


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Get a product in the active tenant",
)
async def get_product(
    product_id: UUID,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_MANAGE_ROLES)),
    ],
) -> ProductResponse:
    """Fetch a single product by ID within the active tenant."""
    _tenant_ctx, session = ctx_and_session
    product = (
        await session.execute(select(Product).where(Product.id == product_id))
    ).scalar_one_or_none()
    if product is None:
        raise AppError(
            code="product_not_found",
            message="Product not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return serialize_product(product)


@router.patch(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Update a product, stock quantity, or active status",
)
async def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_MANAGE_ROLES)),
    ],
) -> ProductResponse:
    """Update product attributes, stock quantity, or active status."""
    tenant_ctx, session = ctx_and_session
    product = (
        await session.execute(select(Product).where(Product.id == product_id))
    ).scalar_one_or_none()
    if product is None:
        raise AppError(
            code="product_not_found",
            message="Product not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    if payload.name is not None:
        product.name = payload.name.strip()
    if payload.description is not None:
        product.description = payload.description
    if payload.sku is not None:
        product.sku = payload.sku
    if payload.price_minor is not None:
        product.price_minor = payload.price_minor
    if payload.stock_quantity is not None:
        product.stock_quantity = payload.stock_quantity
    if payload.is_active is not None:
        product.is_active = payload.is_active
    if payload.metadata is not None:
        product.metadata_ = dict(payload.metadata)

    try:
        session.add(
            AuditLog(
                id=uuid4(),
                tenant_id=tenant_ctx.tenant_id,
                actor_user_id=tenant_ctx.actor_id,
                action="product.updated",
                resource_type="product",
                resource_id=str(product.id),
                details={"is_active": product.is_active, "stock_quantity": product.stock_quantity},
            )
        )
        await session.flush()
        await session.refresh(product)
    except IntegrityError as exc:
        raise AppError(
            code="product_conflict",
            message="A product with this SKU already exists in this tenant",
            status_code=status.HTTP_409_CONFLICT,
        ) from exc

    return serialize_product(product)
