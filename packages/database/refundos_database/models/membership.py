"""TenantMembership SQLAlchemy model with RLS and single-active-owner constraint."""

from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from refundos_database.base import Base, TenantMixin, TimestampMixin
from refundos_database.models.enums import MembershipStatus


class TenantMembership(Base, TenantMixin, TimestampMixin):
    """Tenant-scoped membership linking a user to a tenant with a role and status."""

    __tablename__ = "tenant_memberships"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        UniqueConstraint("tenant_id", "user_id", name="uq_tenant_memberships_tenant_id_user_id"),
        UniqueConstraint("tenant_id", "id", name="uq_tenant_memberships_tenant_id_id"),
        Index(
            "ix_tenant_memberships_single_active_owner",
            "tenant_id",
            unique=True,
            postgresql_where=text("role = 'owner' AND status = 'active'"),
        ),
        CheckConstraint(
            "role IN ('owner', 'admin', 'refund_reviewer', 'customer')",
            name="valid_role",
        ),
        CheckConstraint(
            "status IN ('invited', 'active', 'suspended')",
            name="valid_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=MembershipStatus.ACTIVE.value,
        server_default=MembershipStatus.ACTIVE.value,
    )
