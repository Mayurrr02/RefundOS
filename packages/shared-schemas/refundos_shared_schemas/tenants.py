"""Tenant and membership schemas for RefundOS."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from refundos_shared_schemas.auth import _normalize_and_validate_email


class CreateTenantRequest(BaseModel):
    """Request to register a new tenant business."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(
        min_length=2,
        max_length=100,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        description="Lowercase URL-safe tenant slug.",
    )

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("name must be at least 2 characters")
        return cleaned


class SwitchTenantRequest(BaseModel):
    """Request to switch active tenant context and issue a tenant-scoped JWT."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID


class TenantResponse(BaseModel):
    """Tenant summary response."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    slug: str
    status: str
    created_at: datetime


class MembershipSummary(BaseModel):
    """Summary of a user's membership in a tenant."""

    model_config = ConfigDict(frozen=True)

    membership_id: UUID
    tenant_id: UUID
    tenant_name: str
    tenant_slug: str
    tenant_status: str
    role: str
    status: str
    created_at: datetime


class TenantWithMembershipResponse(BaseModel):
    """Response returned when a user creates a new tenant."""

    model_config = ConfigDict(frozen=True)

    tenant: TenantResponse
    membership: MembershipSummary


class AddMemberRequest(BaseModel):
    """Request to add an existing user to the active tenant."""

    model_config = ConfigDict(frozen=True)

    email: str = Field(min_length=3, max_length=320)
    role: Literal["owner", "admin", "refund_reviewer", "customer"]

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_and_validate_email(value)


class UpdateMemberRequest(BaseModel):
    """Request to update a tenant member's role or status."""

    model_config = ConfigDict(frozen=True)

    role: Literal["owner", "admin", "refund_reviewer", "customer"] | None = None
    status: Literal["invited", "active", "suspended"] | None = None


class TenantMemberResponse(BaseModel):
    """Tenant membership details."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    user_id: UUID
    role: str
    status: str
    created_at: datetime
    updated_at: datetime


class ReviewerCheckResponse(BaseModel):
    """Response for the reviewer-scoped authorization check endpoint."""

    model_config = ConfigDict(frozen=True)

    tenant_id: UUID
    user_id: UUID
    role: str
    status: str
