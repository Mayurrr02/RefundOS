"""SQLAlchemy 2.x declarative base and multi-tenant mixins."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKeyConstraint, MetaData, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for all RefundOS SQLAlchemy models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """Adds UTC creation and update timestamps."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class TenantMixin:
    """Marks a table as tenant-owned with a non-null indexed tenant_id for RLS."""

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        index=True,
    )


class TenantScopedMixin(TenantMixin):
    """Reusable mixin for future tenant-owned tables with composite FK convention.

    Subclasses should define ``id: Mapped[UUID]`` and include
    ``UniqueConstraint("tenant_id", "id")`` plus ``tenant_scoped_fk(...)``
    to enforce cross-table tenant integrity at the database layer.
    """


def tenant_scoped_fk(
    local_fk_column: str,
    target_table: str,
    *,
    ondelete: str = "RESTRICT",
) -> ForeignKeyConstraint:
    """Build a composite (tenant_id, <fk>) -> target_table(tenant_id, id) constraint."""
    return ForeignKeyConstraint(
        ["tenant_id", local_fk_column],
        [f"{target_table}.tenant_id", f"{target_table}.id"],
        ondelete=ondelete,
    )
