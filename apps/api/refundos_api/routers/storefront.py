"""Tenant-scoped storefront catalog, cart, checkout, and customer order endpoints."""

import hashlib
import hmac
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from refundos_database import (
    Cart,
    CartItem,
    CartStatus,
    Customer,
    Order,
    OrderItem,
    OrderStatus,
    PaymentAttempt,
    PaymentAttemptStatus,
    Product,
    Tenant,
    User,
    set_tenant_rls_context,
)
from refundos_shared_schemas import (
    CartItemAddRequest,
    CartItemResponse,
    CartResponse,
    CheckoutRequest,
    CheckoutResponse,
    OrderResponse,
    ProductResponse,
)
from refundos_shared_schemas.tenants import StoreProfile
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import get_current_user
from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings, get_db_session, get_payment_adapter
from refundos_api.errors import AppError
from refundos_api.payments import PaymentProviderAdapter, PaymentProviderError
from refundos_api.routers.commerce_helpers import (
    calculate_order_totals,
    load_order_response,
    load_orders_for_scope,
    serialize_payment_attempt,
    serialize_product,
)

router = APIRouter(prefix="/storefront/{tenant_slug}", tags=["storefront"])


async def _resolve_active_tenant_id(session: AsyncSession, tenant_slug: str) -> UUID:
    row = (
        (
            await session.execute(
                text("SELECT id FROM resolve_active_tenant_by_slug(:slug)"),
                {"slug": tenant_slug},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(
            code="tenant_not_found",
            message="Active storefront tenant not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return UUID(str(row["id"]))


async def _get_or_provision_customer(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user: User,
) -> Customer:
    """Resolve or auto-provision a Customer record in the tenant (no TenantMembership)."""
    customer = (
        await session.execute(select(Customer).where(Customer.email == user.email))
    ).scalar_one_or_none()
    if customer is not None:
        if customer.user_id is None:
            customer.user_id = user.id
            await session.flush()
        return customer

    customer = Customer(
        id=uuid4(),
        tenant_id=tenant_id,
        user_id=user.id,
        name=user.full_name,
        email=user.email,
    )
    session.add(customer)
    await session.flush()
    await session.refresh(customer)
    return customer


async def _get_or_create_active_cart(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    customer_id: UUID,
) -> Cart:
    cart = (
        await session.execute(
            select(Cart)
            .where(
                Cart.customer_id == customer_id,
                Cart.status == CartStatus.ACTIVE.value,
            )
            .order_by(Cart.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if cart is not None:
        return cart

    cart = Cart(
        id=uuid4(),
        tenant_id=tenant_id,
        customer_id=customer_id,
        status=CartStatus.ACTIVE.value,
    )
    session.add(cart)
    await session.flush()
    await session.refresh(cart)
    return cart


async def _serialize_cart(session: AsyncSession, cart: Cart) -> CartResponse:
    rows = (
        await session.execute(
            select(CartItem, Product)
            .join(Product, Product.id == CartItem.product_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.created_at.asc())
        )
    ).all()

    items: list[CartItemResponse] = []
    subtotal = 0
    settings = await session.scalar(select(Tenant.settings).where(Tenant.id == cart.tenant_id))
    currency = (settings or {}).get("store", {}).get("currency", "INR")
    for cart_item, product in rows:
        currency = product.currency
        line_total = product.price_minor * cart_item.quantity
        subtotal += line_total
        items.append(
            CartItemResponse(
                id=cart_item.id,
                product_id=product.id,
                product_name=product.name,
                unit_price_minor=product.price_minor,
                currency=product.currency,
                quantity=cart_item.quantity,
                line_total_minor=line_total,
            )
        )

    profile = (settings or {}).get("store")
    tax, shipping, total = calculate_order_totals(
        subtotal, StoreProfile.model_validate(profile) if profile else None
    )
    return CartResponse(
        tax_minor=tax,
        shipping_minor=shipping,
        total_minor=total,
        id=cart.id,
        tenant_id=cart.tenant_id,
        customer_id=cart.customer_id,
        status=cart.status,
        items=items,
        subtotal_minor=subtotal,
        currency=currency,
    )


@router.get(
    "/products",
    response_model=list[ProductResponse],
    summary="List active storefront products for a tenant",
)
async def list_storefront_products(
    tenant_slug: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[ProductResponse]:
    """Publicly list active products for the resolved tenant."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        products = (
            (
                await session.execute(
                    select(Product)
                    .where(Product.is_active.is_(True))
                    .order_by(Product.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        return [serialize_product(p) for p in products]


@router.get(
    "/products/{product_id}",
    response_model=ProductResponse,
    summary="Get an active storefront product",
)
async def get_storefront_product(
    tenant_slug: str,
    product_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProductResponse:
    """Publicly fetch an active product by ID for the resolved tenant."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        product = (
            await session.execute(
                select(Product).where(
                    Product.id == product_id,
                    Product.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if product is None:
            raise AppError(
                code="product_not_found",
                message="Product not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return serialize_product(product)


@router.get(
    "/cart",
    response_model=CartResponse,
    summary="Get the customer's active cart",
)
async def get_cart(
    tenant_slug: str,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CartResponse:
    """Return the authenticated customer's active cart in this storefront."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        cart = await _get_or_create_active_cart(
            session,
            tenant_id=tenant_id,
            customer_id=customer.id,
        )
        return await _serialize_cart(session, cart)


@router.post(
    "/cart",
    response_model=CartResponse,
    summary="Create or return the customer's active cart",
)
async def ensure_cart(
    tenant_slug: str,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CartResponse:
    """Ensure an active cart exists for the authenticated customer."""
    return await get_cart(tenant_slug=tenant_slug, user=user, session=session)


@router.post(
    "/cart/items",
    response_model=CartResponse,
    summary="Add or set an item quantity in the active cart",
)
async def add_cart_item(
    tenant_slug: str,
    payload: CartItemAddRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CartResponse:
    """Add or update a product quantity in the customer's active cart."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        cart = await _get_or_create_active_cart(
            session,
            tenant_id=tenant_id,
            customer_id=customer.id,
        )

        product = (
            await session.execute(
                select(Product).where(
                    Product.id == payload.product_id,
                    Product.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if product is None:
            raise AppError(
                code="product_not_found",
                message="Product not found or inactive",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if product.stock_quantity < payload.quantity:
            raise AppError(
                code="insufficient_stock",
                message="Requested quantity exceeds available stock",
                status_code=status.HTTP_409_CONFLICT,
            )

        existing_item = (
            await session.execute(
                select(CartItem).where(
                    CartItem.cart_id == cart.id,
                    CartItem.product_id == product.id,
                )
            )
        ).scalar_one_or_none()
        if existing_item is not None:
            existing_item.quantity = payload.quantity
        else:
            session.add(
                CartItem(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    cart_id=cart.id,
                    product_id=product.id,
                    quantity=payload.quantity,
                )
            )
        await session.flush()
        return await _serialize_cart(session, cart)


@router.delete(
    "/cart/items/{product_id}",
    response_model=CartResponse,
    summary="Remove an item from the active cart",
)
async def remove_cart_item(
    tenant_slug: str,
    product_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CartResponse:
    """Remove a product from the customer's active cart."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        cart = await _get_or_create_active_cart(
            session,
            tenant_id=tenant_id,
            customer_id=customer.id,
        )
        await session.execute(
            delete(CartItem).where(
                CartItem.cart_id == cart.id,
                CartItem.product_id == product_id,
            )
        )
        await session.flush()
        return await _serialize_cart(session, cart)


@router.post(
    "/checkout",
    response_model=CheckoutResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Checkout active cart, reserve stock, and initiate payment",
)
async def checkout(
    tenant_slug: str,
    payload: CheckoutRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
) -> CheckoutResponse:
    """Convert active cart into an order using DB-locked inventory and idempotency."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)

        # Idempotent replay check
        existing_order = (
            await session.execute(
                select(Order).where(Order.idempotency_key == payload.idempotency_key)
            )
        ).scalar_one_or_none()
        if existing_order is not None:
            if existing_order.customer_id != customer.id:
                raise AppError(
                    code="idempotency_conflict",
                    message="Idempotency key already used by another customer",
                    status_code=status.HTTP_409_CONFLICT,
                )
            order_resp = await load_order_response(session, existing_order)
            return CheckoutResponse(
                order=order_resp,
                payment=order_resp.payment_attempts[0],
                replayed=True,
            )

        cart = await _get_or_create_active_cart(
            session,
            tenant_id=tenant_id,
            customer_id=customer.id,
        )
        cart_items = (
            (
                await session.execute(
                    select(CartItem)
                    .where(CartItem.cart_id == cart.id)
                    .order_by(CartItem.product_id.asc())
                )
            )
            .scalars()
            .all()
        )
        if not cart_items:
            raise AppError(
                code="empty_cart",
                message="Cannot checkout an empty cart",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        # Lock products in deterministic UUID order to prevent deadlocks
        product_ids = sorted(item.product_id for item in cart_items)
        locked_products = (
            (
                await session.execute(
                    select(Product)
                    .where(Product.id.in_(product_ids))
                    .order_by(Product.id.asc())
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        products_by_id = {p.id: p for p in locked_products}

        subtotal_minor = 0
        currency: str | None = None
        order_items_data: list[tuple[Product, int, int]] = []

        for item in cart_items:
            product = products_by_id.get(item.product_id)
            if product is None or not product.is_active:
                raise AppError(
                    code="product_unavailable",
                    message="One or more products in your cart are unavailable",
                    status_code=status.HTTP_409_CONFLICT,
                )
            if product.stock_quantity < item.quantity:
                raise AppError(
                    code="insufficient_stock",
                    message=f"Insufficient stock for {product.name}",
                    status_code=status.HTTP_409_CONFLICT,
                )
            if currency is None:
                currency = product.currency
            elif product.currency != currency:
                raise AppError(
                    code="currency_mismatch",
                    message="All cart items must share the same currency",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            line_total = product.price_minor * item.quantity
            subtotal_minor += line_total
            order_items_data.append((product, item.quantity, line_total))

        assert currency is not None
        settings = await session.scalar(select(Tenant.settings).where(Tenant.id == tenant_id))
        profile = (settings or {}).get("store")
        store = StoreProfile.model_validate(profile) if profile else None
        if store and store.currency != currency:
            raise AppError(
                code="currency_mismatch",
                message="Cart currency differs from store currency",
                status_code=400,
            )
        tax_minor, shipping_minor, total_minor = calculate_order_totals(subtotal_minor, store)

        if (
            payload.expected_total_minor is not None and payload.expected_total_minor != total_minor
        ) or (payload.expected_currency is not None and payload.expected_currency != currency):
            raise AppError(
                code="checkout_total_changed",
                message="Your total changed. Refresh checkout to review it before paying.",
                status_code=409,
            )

        order_id = uuid4()
        order_number = f"ORD-{order_id.hex[:10].upper()}"

        try:
            payment_result = await payment_adapter.create_order(
                amount_minor=total_minor,
                currency=currency,
                receipt=order_number,
                idempotency_key=payload.idempotency_key,
            )
        except PaymentProviderError as exc:
            # Record failed payment attempt & order without decrementing stock or marking paid
            failed_order = Order(
                id=order_id,
                tenant_id=tenant_id,
                customer_id=customer.id,
                order_number=order_number,
                status=OrderStatus.PAYMENT_FAILED.value,
                subtotal_minor=subtotal_minor,
                tax_minor=tax_minor,
                shipping_minor=shipping_minor,
                total_minor=total_minor,
                currency=currency,
                shipping_address=dict(payload.shipping_address),
                billing_address=dict(payload.billing_address),
                idempotency_key=payload.idempotency_key,
            )
            session.add(failed_order)
            for product, qty, line_total in order_items_data:
                session.add(
                    OrderItem(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        order_id=order_id,
                        product_id=product.id,
                        product_name=product.name,
                        sku=product.sku,
                        unit_price_minor=product.price_minor,
                        quantity=qty,
                        line_total_minor=line_total,
                    )
                )
            failed_attempt = PaymentAttempt(
                id=uuid4(),
                tenant_id=tenant_id,
                order_id=order_id,
                provider=payment_adapter.provider_name,
                amount_minor=total_minor,
                currency=currency,
                status=PaymentAttemptStatus.FAILED.value,
                idempotency_key=payload.idempotency_key,
                failure_reason=exc.message,
            )
            session.add(failed_attempt)
            await session.flush()
            await session.refresh(failed_order)
            await session.refresh(failed_attempt)
            order_resp = await load_order_response(session, failed_order)
            return CheckoutResponse(
                order=order_resp,
                payment=serialize_payment_attempt(failed_attempt),
                replayed=False,
            )

        # Only the offline provider can capture at checkout. Razorpay requires a webhook.
        simulated = payment_adapter.provider_name == "demo"
        # Payment order initiated cleanly -> reserve stock and convert cart
        for product, qty, _ in order_items_data:
            product.stock_quantity -= qty
        cart.status = CartStatus.CONVERTED.value

        order = Order(
            id=order_id,
            tenant_id=tenant_id,
            customer_id=customer.id,
            order_number=order_number,
            status=OrderStatus.PAID.value if simulated else OrderStatus.PENDING_PAYMENT.value,
            subtotal_minor=subtotal_minor,
            tax_minor=tax_minor,
            shipping_minor=shipping_minor,
            total_minor=total_minor,
            currency=currency,
            shipping_address=dict(payload.shipping_address),
            billing_address=dict(payload.billing_address),
            idempotency_key=payload.idempotency_key,
        )
        session.add(order)
        for product, qty, line_total in order_items_data:
            session.add(
                OrderItem(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    order_id=order_id,
                    product_id=product.id,
                    product_name=product.name,
                    sku=product.sku,
                    unit_price_minor=product.price_minor,
                    quantity=qty,
                    line_total_minor=line_total,
                )
            )

        attempt = PaymentAttempt(
            id=uuid4(),
            tenant_id=tenant_id,
            order_id=order_id,
            provider=payment_result.provider,
            provider_order_id=payment_result.provider_order_id,
            provider_payment_id=payment_result.provider_payment_id if simulated else None,
            amount_minor=payment_result.amount_minor,
            currency=payment_result.currency,
            status=payment_result.status.value,
            idempotency_key=payload.idempotency_key,
            provider_created_at=payment_result.provider_created_at,
        )
        session.add(attempt)
        await session.flush()
        await session.refresh(order)
        await session.refresh(attempt)
        order_resp = await load_order_response(session, order)
        return CheckoutResponse(
            order=order_resp,
            payment=serialize_payment_attempt(attempt),
            replayed=False,
        )


@router.get(
    "/orders",
    response_model=list[OrderResponse],
    summary="List the authenticated customer's orders in this storefront",
)
async def list_customer_orders(
    tenant_slug: str,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[OrderResponse]:
    """Return orders belonging to the authenticated customer in this tenant."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        return await load_orders_for_scope(session, customer_id=customer.id)


@router.get(
    "/orders/{order_id}",
    response_model=OrderResponse,
    summary="Get a customer order detail in this storefront",
)
async def get_customer_order(
    tenant_slug: str,
    order_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> OrderResponse:
    """Return a single order belonging to the authenticated customer in this tenant."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        order = (
            await session.execute(
                select(Order).where(
                    Order.id == order_id,
                    Order.customer_id == customer.id,
                )
            )
        ).scalar_one_or_none()
        if order is None:
            raise AppError(
                code="order_not_found",
                message="Order not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return await load_order_response(session, order)


class RazorpayCheckoutResult(BaseModel):
    razorpay_order_id: str = Field(pattern=r"^order_[a-zA-Z0-9_]+$", max_length=128)
    razorpay_payment_id: str = Field(pattern=r"^pay_[a-zA-Z0-9_]+$", max_length=128)
    razorpay_signature: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.post("/orders/{order_id}/verify-payment")
async def verify_checkout_payment(
    tenant_slug: str,
    order_id: UUID,
    payload: RazorpayCheckoutResult,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> dict[str, bool]:
    """Authenticate the Checkout response. Only the webhook confirms capture."""
    if not settings.checkout_key_id or not settings.razorpay_key_secret:
        raise AppError(code="payment_unavailable", message="Checkout unavailable", status_code=503)

    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        attempt = (
            await session.execute(
                select(PaymentAttempt)
                .join(Order, Order.id == PaymentAttempt.order_id)
                .join(Customer, Customer.id == Order.customer_id)
                .where(
                    Customer.user_id == user.id,
                    Customer.tenant_id == tenant_id,
                    Order.tenant_id == tenant_id,
                    Order.id == order_id,
                    PaymentAttempt.tenant_id == tenant_id,
                    PaymentAttempt.provider == "razorpay",
                    PaymentAttempt.provider_order_id == payload.razorpay_order_id,
                )
                .with_for_update(of=PaymentAttempt)
            )
        ).scalar_one_or_none()
        if attempt is None or not attempt.provider_order_id:
            raise AppError(code="payment_not_found", message="Payment not found", status_code=404)

        expected = hmac.new(
            settings.razorpay_key_secret.get_secret_value().encode(),
            f"{attempt.provider_order_id}|{payload.razorpay_payment_id}".encode(),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, payload.razorpay_signature):
            raise AppError(
                code="invalid_checkout_signature",
                message="Invalid payment signature",
                status_code=400,
            )
        if attempt.provider_payment_id not in (None, payload.razorpay_payment_id):
            raise AppError(code="payment_conflict", message="Payment ID mismatch", status_code=409)
        if attempt.status == PaymentAttemptStatus.PENDING.value:
            attempt.provider_payment_id = payload.razorpay_payment_id
        return {"verified": True}
