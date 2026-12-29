"""Order, OrderItem, and explicit order state machine."""

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from refundos_database.base import Base, TenantScopedMixin, TimestampMixin, tenant_scoped_fk
from refundos_database.models.enums import OrderStatus

ORDER_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING_PAYMENT: frozenset(
        {OrderStatus.PAID, OrderStatus.PAYMENT_FAILED, OrderStatus.CANCELLED}
    ),
    OrderStatus.PAYMENT_FAILED: frozenset({OrderStatus.PAID, OrderStatus.CANCELLED}),
    OrderStatus.PAID: frozenset({OrderStatus.FULFILLED, OrderStatus.CANCELLED}),
    OrderStatus.FULFILLED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}


def can_transition_order(current: str, target: str) -> bool:
    """Return True if an order can transition from current status to target status."""
    try:
        current_enum = OrderStatus(current)
        target_enum = OrderStatus(target)
    except ValueError:
        return False
    return target_enum in ORDER_TRANSITIONS[current_enum]


class Order(Base, TenantScopedMixin, TimestampMixin):
    """Tenant-scoped customer order."""

    __tablename__ = "orders"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("customer_id", "customers", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_orders_tenant_id_id"),
        UniqueConstraint("tenant_id", "order_number", name="uq_orders_tenant_id_order_number"),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_orders_tenant_id_idempotency_key",
        ),
        CheckConstraint(
            "status IN ('pending_payment', 'paid', 'payment_failed', 'cancelled', 'fulfilled')",
            name="valid_status",
        ),
        CheckConstraint(
            "subtotal_minor >= 0 AND tax_minor >= 0 AND shipping_minor >= 0 AND total_minor >= 0",
            name="non_negative_amounts",
        ),
        CheckConstraint("char_length(currency) = 3", name="valid_currency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    order_number: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=OrderStatus.PENDING_PAYMENT.value,
        server_default=OrderStatus.PENDING_PAYMENT.value,
    )
    subtotal_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shipping_minor: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="INR",
        server_default="INR",
    )
    shipping_address: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    billing_address: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)


class OrderItem(Base, TenantScopedMixin, TimestampMixin):
    """Immutable snapshot of a purchased product line item."""

    __tablename__ = "order_items"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("order_id", "orders", ondelete="CASCADE"),
        tenant_scoped_fk("product_id", "products", ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "id", name="uq_order_items_tenant_id_id"),
        CheckConstraint("quantity > 0", name="positive_quantity"),
        CheckConstraint(
            "unit_price_minor >= 0 AND line_total_minor >= 0",
            name="non_negative_amounts",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    unit_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_minor: Mapped[int] = mapped_column(Integer, nullable=False)
