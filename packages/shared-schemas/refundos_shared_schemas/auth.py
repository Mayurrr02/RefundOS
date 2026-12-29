"""Authentication and user schemas for RefundOS."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_and_validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        raise ValueError("Invalid email address")
    local, domain = cleaned.rsplit("@", 1)
    if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("Invalid email address")
    return cleaned


class RegisterRequest(BaseModel):
    """User registration request."""

    model_config = ConfigDict(frozen=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_and_validate_email(value)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("full_name must not be blank")
        return cleaned


class LoginRequest(BaseModel):
    """User login request."""

    model_config = ConfigDict(frozen=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_and_validate_email(value)


class TokenResponse(BaseModel):
    """Bearer access token response."""

    model_config = ConfigDict(frozen=True)

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    active_tenant_id: UUID | None = None


class UserResponse(BaseModel):
    """Authenticated user profile response."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    email: str
    full_name: str
    is_platform_admin: bool
    is_active: bool
    active_tenant_id: UUID | None = None
    created_at: datetime
