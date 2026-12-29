"""Cart and CartItem SQLAlchemy models."""

from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from refundos_database.base import Base, TenantScopedMixin, TimestampMixin, tenant_scoped_fk
from refundos_database.models.enums import CartStatus


class Cart(Base, TenantScopedMixin, TimestampMixin):
    """Tenant-scoped customer shopping cart."""

    __tablename__ = "carts"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("customer_id", "customers", ondelete="CASCADE"),
        UniqueConstraint("tenant_id", "id", name="uq_carts_tenant_id_id"),
        CheckConstraint(
            "status IN ('active', 'converted', 'abandoned')",
            name="valid_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CartStatus.ACTIVE.value,
        server_default=CartStatus.ACTIVE.value,
    )


class CartItem(Base, TenantScopedMixin, TimestampMixin):
    """Line item inside a shopping cart."""

    __tablename__ = "cart_items"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        tenant_scoped_fk("cart_id", "carts", ondelete="CASCADE"),
        tenant_scoped_fk("product_id", "products", ondelete="RESTRICT"),
        UniqueConstraint(
            "tenant_id",
            "cart_id",
            "product_id",
            name="uq_cart_items_tenant_cart_product",
        ),
        CheckConstraint("quantity > 0", name="positive_quantity"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    cart_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
