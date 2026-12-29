"""Idempotent demo seed script for local testing of RefundOS."""

import asyncio
import os
from uuid import uuid4

from refundos_api.auth.security import hash_password
from refundos_database import (
    Customer,
    MembershipRole,
    MembershipStatus,
    Order,
    OrderItem,
    OrderStatus,
    PaymentAttempt,
    PaymentAttemptStatus,
    Product,
    User,
    create_async_engine_from_url,
    create_session_factory,
    set_tenant_rls_context,
)
from sqlalchemy import select, text


async def seed() -> None:
    database_url = os.environ["DATABASE_URL"]
    engine = create_async_engine_from_url(database_url)
    session_factory = create_session_factory(engine)

    async with session_factory() as session, session.begin():
        # 1. Users (idempotent lookup by normalized email)
        async def get_or_create_user(email: str, full_name: str, password: str) -> User:
            existing = (
                await session.execute(select(User).where(User.email == email))
            ).scalar_one_or_none()
            if existing is not None:
                return existing
            user = User(
                id=uuid4(),
                email=email,
                password_hash=hash_password(password),
                full_name=full_name,
                is_active=True,
                is_platform_admin=False,
            )
            session.add(user)
            await session.flush()
            return user

        owner_user = await get_or_create_user("admin@acme.test", "Acme Admin", "Password123!")
        reviewer_user = await get_or_create_user(
            "reviewer@acme.test", "Acme Reviewer", "Password123!"
        )
        customer_user = await get_or_create_user(
            "customer@acme.test", "Demo Customer", "Password123!"
        )

        # 2. Tenant: acme-store (via SECURITY DEFINER helper so RLS stays strict)
        tenant_row = (
            (
                await session.execute(
                    text("SELECT id, name, slug FROM resolve_active_tenant_by_slug(:slug)"),
                    {"slug": "acme-store"},
                )
            )
            .mappings()
            .first()
        )
        if tenant_row is None:
            created = (
                (
                    await session.execute(
                        text(
                            "SELECT tenant_id FROM create_tenant_with_owner("
                            ":tenant_id, :name, :slug, :owner_id, :membership_id)"
                        ),
                        {
                            "tenant_id": uuid4(),
                            "name": "Acme Store",
                            "slug": "acme-store",
                            "owner_id": owner_user.id,
                            "membership_id": uuid4(),
                        },
                    )
                )
                .mappings()
                .first()
            )
            assert created is not None
            tenant_id = created["tenant_id"]
        else:
            tenant_id = tenant_row["id"]

        # 3. Bind tenant RLS context for all tenant-scoped inserts
        await set_tenant_rls_context(session, tenant_id)

        # Ensure reviewer membership exists
        reviewer_mem = (
            (
                await session.execute(
                    text(
                        "SELECT membership_id FROM get_user_membership_for_tenant("
                        ":user_id, :tenant_id)"
                    ),
                    {"user_id": reviewer_user.id, "tenant_id": tenant_id},
                )
            )
            .mappings()
            .first()
        )
        if reviewer_mem is None:
            await session.execute(
                text(
                    "INSERT INTO tenant_memberships (id, tenant_id, user_id, role, status) "
                    "VALUES (:id, :tenant_id, :user_id, :role, :status)"
                ),
                {
                    "id": uuid4(),
                    "tenant_id": tenant_id,
                    "user_id": reviewer_user.id,
                    "role": MembershipRole.REFUND_REVIEWER.value,
                    "status": MembershipStatus.ACTIVE.value,
                },
            )

        # 4. Products (INR minor units: paise)
        async def get_or_create_product(
            slug: str,
            name: str,
            sku: str,
            price_minor: int,
            stock: int,
            description: str,
        ) -> Product:
            existing = (
                await session.execute(
                    select(Product).where(
                        Product.tenant_id == tenant_id,
                        Product.slug == slug,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing
            product = Product(
                id=uuid4(),
                tenant_id=tenant_id,
                name=name,
                slug=slug,
                sku=sku,
                description=description,
                price_minor=price_minor,
                currency="INR",
                stock_quantity=stock,
                is_active=True,
                metadata_={"category": "electronics"},
            )
            session.add(product)
            await session.flush()
            return product

        mouse = await get_or_create_product(
            "wireless-mouse",
            "Wireless Ergonomic Mouse",
            "ACME-MOUSE-01",
            150000,  # INR 1,500.00
            50,
            "Compact wireless mouse eligible for automatic low-value refunds.",
        )
        keyboard = await get_or_create_product(
            "mechanical-keyboard",
            "Mechanical Keyboard",
            "ACME-KEYB-02",
            350000,  # INR 3,500.00
            30,
            "Tactile mechanical keyboard.",
        )
        monitor = await get_or_create_product(
            "4k-studio-monitor",
            "4K Studio Monitor",
            "ACME-MON-03",
            1200000,  # INR 12,000.00
            20,
            "High-value 27-inch 4K monitor (refunds > INR 5,000 require human approval).",
        )

        # 5. Customer record (no TenantMembership!)
        customer = (
            await session.execute(
                select(Customer).where(
                    Customer.tenant_id == tenant_id,
                    Customer.email == customer_user.email,
                )
            )
        ).scalar_one_or_none()
        if customer is None:
            customer = Customer(
                id=uuid4(),
                tenant_id=tenant_id,
                user_id=customer_user.id,
                name=customer_user.full_name,
                email=customer_user.email,
                phone="+91-9876543210",
            )
            session.add(customer)
            await session.flush()

        # 6. Pre-paid Demo Orders for testing Low (auto-approved) & High (human approval) refunds
        async def create_paid_order(
            order_number: str,
            product: Product,
            qty: int,
            shipping_minor: int,
            idem_key: str,
        ) -> None:
            existing = (
                await session.execute(
                    select(Order).where(
                        Order.tenant_id == tenant_id,
                        Order.order_number == order_number,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return

            subtotal = product.price_minor * qty
            tax = (subtotal * 18) // 100
            total = subtotal + tax + shipping_minor

            order = Order(
                id=uuid4(),
                tenant_id=tenant_id,
                customer_id=customer.id,
                order_number=order_number,
                status=OrderStatus.PAID.value,
                subtotal_minor=subtotal,
                tax_minor=tax,
                shipping_minor=shipping_minor,
                total_minor=total,
                currency="INR",
                shipping_address={"city": "Bengaluru", "country": "IN"},
                billing_address={"city": "Bengaluru", "country": "IN"},
                idempotency_key=idem_key,
            )
            session.add(order)
            await session.flush()

            session.add(
                OrderItem(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    order_id=order.id,
                    product_id=product.id,
                    product_name=product.name,
                    sku=product.sku,
                    unit_price_minor=product.price_minor,
                    quantity=qty,
                    line_total_minor=subtotal,
                )
            )
            session.add(
                PaymentAttempt(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    order_id=order.id,
                    provider="razorpay",
                    provider_order_id=f"order_demo_{order_number.lower()}",
                    provider_payment_id=f"pay_demo_{order_number.lower()}",
                    amount_minor=total,
                    currency="INR",
                    status=PaymentAttemptStatus.CAPTURED.value,
                    idempotency_key=f"pay-{idem_key}",
                )
            )

        await create_paid_order(
            "ORD-DEMO-LOW-1001",
            mouse,
            1,
            5000,
            "demo-seed-low-1001",
        )
        await create_paid_order(
            "ORD-DEMO-HIGH-1002",
            monitor,
            1,
            0,
            "demo-seed-high-1002",
        )
        _ = keyboard

    await engine.dispose()
    print("Seeded Acme Store (acme-store) with users, products, and 2 paid demo orders.")


if __name__ == "__main__":
    asyncio.run(seed())
