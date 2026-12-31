"""Shared commerce serialization and deterministic calculation helpers."""

from collections import defaultdict
from collections.abc import Sequence
from itertools import batched
from uuid import UUID

from refundos_database import Order, OrderItem, PaymentAttempt, Product
from refundos_shared_schemas import (
    OrderItemResponse,
    OrderResponse,
    PaymentAttemptResponse,
    ProductResponse,
)
from refundos_shared_schemas.tenants import StoreProfile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def calculate_order_totals(
    subtotal_minor: int, store: StoreProfile | None = None
) -> tuple[int, int, int]:
    """Compute (tax_minor, shipping_minor, total_minor) using integer minor-unit math.

    Legacy stores without a profile retain the following defaults.
    - Tax: 18% GST rounded down to integer minor units.
    - Shipping: Free (0) for subtotals >= 100000 minor units (INR 1,000) or empty,
      otherwise 5000 minor units (INR 50).
    """
    if store is None:
        store = StoreProfile(tax_bps=1800, shipping_minor=5000, free_shipping_minor=100000)
    tax_minor = (subtotal_minor * store.tax_bps) // 10000
    free = store.free_shipping_minor is not None and subtotal_minor >= store.free_shipping_minor
    shipping_minor = 0 if free or subtotal_minor == 0 else store.shipping_minor
    total_minor = subtotal_minor + tax_minor + shipping_minor
    return tax_minor, shipping_minor, total_minor


def serialize_product(product: Product) -> ProductResponse:
    """Convert a Product ORM instance into ProductResponse."""
    return ProductResponse(
        id=product.id,
        tenant_id=product.tenant_id,
        name=product.name,
        slug=product.slug,
        description=product.description,
        sku=product.sku,
        price_minor=product.price_minor,
        currency=product.currency,
        stock_quantity=product.stock_quantity,
        is_active=product.is_active,
        metadata=dict(product.metadata_ or {}),
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def serialize_payment_attempt(attempt: PaymentAttempt) -> PaymentAttemptResponse:
    """Convert a PaymentAttempt ORM instance into PaymentAttemptResponse."""
    return PaymentAttemptResponse(
        id=attempt.id,
        provider=attempt.provider,
        provider_order_id=attempt.provider_order_id,
        provider_payment_id=attempt.provider_payment_id,
        amount_minor=attempt.amount_minor,
        currency=attempt.currency,
        status=attempt.status,
        failure_reason=attempt.failure_reason,
        created_at=attempt.created_at,
    )


async def load_order_response(session: AsyncSession, order: Order) -> OrderResponse:
    """Load an Order's items and payment attempts and serialize to OrderResponse."""
    return (await _load_order_responses(session, [order]))[0]


async def _load_order_responses(
    session: AsyncSession, orders: Sequence[Order]
) -> list[OrderResponse]:
    """Fetch children in bounded batches, preserving the parent and child order."""
    responses: list[OrderResponse] = []
    for batch in batched(orders, 500):
        ids = [order.id for order in batch]
        items: dict[UUID, list[OrderItem]] = defaultdict(list)
        attempts: dict[UUID, list[PaymentAttempt]] = defaultdict(list)
        for item in await session.scalars(
            select(OrderItem)
            .where(OrderItem.order_id.in_(ids))
            .order_by(OrderItem.created_at, OrderItem.id)
        ):
            items[item.order_id].append(item)
        for attempt in await session.scalars(
            select(PaymentAttempt)
            .where(PaymentAttempt.order_id.in_(ids))
            .order_by(PaymentAttempt.created_at, PaymentAttempt.id)
        ):
            attempts[attempt.order_id].append(attempt)
        responses.extend(
            _serialize_order(order, items[order.id], attempts[order.id]) for order in batch
        )
    return responses


def _serialize_order(
    order: Order, order_items: list[OrderItem], payments: list[PaymentAttempt]
) -> OrderResponse:
    items = [
        OrderItemResponse(
            id=item.id,
            product_id=item.product_id,
            product_name=item.product_name,
            sku=item.sku,
            unit_price_minor=item.unit_price_minor,
            quantity=item.quantity,
            line_total_minor=item.line_total_minor,
        )
        for item in order_items
    ]
    attempts = [serialize_payment_attempt(a) for a in payments]
    return OrderResponse(
        id=order.id,
        tenant_id=order.tenant_id,
        customer_id=order.customer_id,
        order_number=order.order_number,
        status=order.status,
        subtotal_minor=order.subtotal_minor,
        tax_minor=order.tax_minor,
        shipping_minor=order.shipping_minor,
        total_minor=order.total_minor,
        currency=order.currency,
        shipping_address=dict(order.shipping_address or {}),
        billing_address=dict(order.billing_address or {}),
        items=items,
        payment_attempts=attempts,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


async def load_orders_for_scope(
    session: AsyncSession,
    *,
    customer_id: UUID | None = None,
) -> list[OrderResponse]:
    """Load orders (optionally filtered by customer_id) within the active RLS context."""
    stmt = select(Order).order_by(Order.created_at.desc())
    if customer_id is not None:
        stmt = stmt.where(Order.customer_id == customer_id)
    orders = (await session.execute(stmt)).scalars().all()
    return await _load_order_responses(session, orders)
