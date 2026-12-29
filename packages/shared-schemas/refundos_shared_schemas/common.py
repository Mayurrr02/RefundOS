"""Shared Pydantic schemas and value objects used across RefundOS services."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HealthStatus(StrEnum):
    """Service or dependency health status."""

    OK = "ok"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


class DependencyHealth(BaseModel):
    """Health status of an individual backend dependency."""

    model_config = ConfigDict(frozen=True)

    status: HealthStatus
    latency_ms: float | None = None
    detail: str | None = None


class HealthResponse(BaseModel):
    """Liveness response payload."""

    model_config = ConfigDict(frozen=True)

    status: HealthStatus
    service: str
    version: str


class ReadinessResponse(BaseModel):
    """Readiness response payload with dependency check details."""

    model_config = ConfigDict(frozen=True)

    status: HealthStatus
    service: str
    version: str
    dependencies: dict[str, DependencyHealth]


class ErrorDetail(BaseModel):
    """Structured error payload."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    """Standard API error envelope."""

    model_config = ConfigDict(frozen=True)

    error: ErrorDetail
    correlation_id: str | None = None


class Money(BaseModel):
    """Immutable monetary value in integer minor currency units (e.g. paise for INR).

    Binary floating-point types are intentionally avoided for financial safety.
    """

    model_config = ConfigDict(frozen=True)

    amount_minor: int = Field(description="Amount in minor currency units (e.g. paise).")
    currency: str = Field(
        min_length=3,
        max_length=3,
        description="ISO 4217 three-letter currency code.",
    )

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        """Normalize and validate ISO 4217 currency code."""
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 alphabetic code")
        return normalized
