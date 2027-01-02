"""Commerce, cart, order, payment, and webhook schemas for RefundOS Phase 2."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_currency(value: str) -> str:
    cleaned = value.strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError("currency must be a 3-letter ISO 4217 code")
    return cleaned


class ProductCreateRequest(BaseModel):
    """Create a product in the active tenant catalog."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(
        min_length=1,
        max_length=120,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    description: str | None = None
    sku: str | None = Field(default=None, max_length=100)
    price_minor: int = Field(ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    stock_quantity: int = Field(default=0, ge=0)
    is_active: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return _normalize_currency(value)


class ProductUpdateRequest(BaseModel):
    """Update product fields, stock, or active flag."""

    model_config = ConfigDict(frozen=True)

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    sku: str | None = Field(default=None, max_length=100)
    price_minor: int | None = Field(default=None, ge=0)
    stock_quantity: int | None = Field(default=None, ge=0)
    is_active: bool | None = None
    metadata: dict[str, Any] | None = None


class ProductResponse(BaseModel):
    """Product catalog item response."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    name: str
    slug: str
    description: str | None
    sku: str | None
    price_minor: int
    currency: str
    stock_quantity: int
    is_active: bool
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class CartItemAddRequest(BaseModel):
    """Add or update an item quantity in the active storefront cart."""

    model_config = ConfigDict(frozen=True)

    product_id: UUID
    quantity: int = Field(ge=1, le=100)


class CartItemResponse(BaseModel):
    """Cart line item with current product snapshot."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    product_id: UUID
    product_name: str
    unit_price_minor: int
    currency: str
    quantity: int
    line_total_minor: int


class CartResponse(BaseModel):
    """Customer shopping cart with computed totals."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    customer_id: UUID
    status: str
    items: list[CartItemResponse]
    subtotal_minor: int
    currency: str
    tax_minor: int
    shipping_minor: int
    total_minor: int


class CheckoutRequest(BaseModel):
    """Checkout request for converting the active cart into an order."""

    model_config = ConfigDict(frozen=True)

    idempotency_key: str = Field(min_length=8, max_length=128)
    expected_total_minor: int | None = Field(default=None, ge=0)
    expected_currency: str | None = None
    shipping_address: dict[str, Any] = Field(default_factory=dict)
    billing_address: dict[str, Any] = Field(default_factory=dict)


class OrderItemResponse(BaseModel):
    """Order line item snapshot."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    product_id: UUID
    product_name: str
    sku: str | None
    unit_price_minor: int
    quantity: int
    line_total_minor: int


class PaymentAttemptResponse(BaseModel):
    """Payment attempt summary."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    provider: str
    provider_order_id: str | None
    provider_payment_id: str | None
    amount_minor: int
    currency: str
    status: str
    failure_reason: str | None
    created_at: datetime


class OrderResponse(BaseModel):
    """Order detail response including items and payment attempts."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    tenant_id: UUID
    customer_id: UUID
    order_number: str
    status: str
    subtotal_minor: int
    tax_minor: int
    shipping_minor: int
    total_minor: int
    currency: str
    shipping_address: dict[str, Any]
    billing_address: dict[str, Any]
    items: list[OrderItemResponse]
    payment_attempts: list[PaymentAttemptResponse]
    created_at: datetime
    updated_at: datetime


class CheckoutResponse(BaseModel):
    """Checkout response with created order and payment initiation details."""

    model_config = ConfigDict(frozen=True)

    order: OrderResponse
    payment: PaymentAttemptResponse
    replayed: bool = False
