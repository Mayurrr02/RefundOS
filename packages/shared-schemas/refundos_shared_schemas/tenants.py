"""Tenant and membership schemas for RefundOS."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from refundos_shared_schemas.auth import _normalize_and_validate_email

STORE_CURRENCIES = frozenset(
    """
AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN
BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL
GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF
KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR
MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR
SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX
USD UYU UZS VES VND VUV WST XAF XCD XCG XOF XPF YER ZAR ZMW ZWG
""".split()  # noqa: SIM905
)


class StoreProfile(BaseModel):
    """Explicit store settings; monetary values are in the store currency's minor units."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    currency: str = "INR"
    time_zone: str = "UTC"
    tax_bps: int = Field(default=0, ge=0, le=10000)
    shipping_minor: int = Field(default=0, ge=0, le=100000000)
    free_shipping_minor: int | None = Field(default=None, ge=0, le=1000000000)

    @field_validator("currency")
    @classmethod
    def valid_currency(cls, value: str) -> str:
        code = value.strip().upper()
        if code not in STORE_CURRENCIES:
            raise ValueError("Unsupported store currency")
        return code

    @field_validator("time_zone")
    @classmethod
    def valid_zone(cls, value: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use an IANA time zone") from exc
        return value


class CreateTenantRequest(BaseModel):
    """Request to register a new tenant business."""

    model_config = ConfigDict(frozen=True)

    store: StoreProfile | None = None
    require_photo: bool = False
    require_video: bool = False
    return_window_days: int = Field(default=30, ge=0, le=365)
    auto_refund_threshold_minor: int | None = Field(default=None, ge=0, le=1000000000)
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

    store: StoreProfile | None = None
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
