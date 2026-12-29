"""Unit tests for shared workspace packages."""

from uuid import uuid4

import pytest
from pydantic import ValidationError
from refundos_database import Base, TenantMixin, TimestampMixin
from refundos_policy_engine import PolicyDecision, PolicyOutcome
from refundos_shared_schemas import Money
from refundos_tenant_context import (
    MissingTenantContextError,
    TenantContext,
    get_current_tenant,
    require_current_tenant,
    tenant_context_scope,
)
from sqlalchemy import Integer
from sqlalchemy.orm import Mapped, mapped_column

pytestmark = pytest.mark.unit


def test_money_normalizes_currency_and_uses_minor_units() -> None:
    money = Money(amount_minor=500000, currency="inr")
    assert money.amount_minor == 500000
    assert money.currency == "INR"


def test_money_rejects_invalid_currency() -> None:
    with pytest.raises(ValidationError):
        Money(amount_minor=100, currency="12$")


def test_tenant_context_scope_sets_and_resets() -> None:
    assert get_current_tenant() is None
    with pytest.raises(MissingTenantContextError):
        require_current_tenant()

    ctx = TenantContext(tenant_id=uuid4(), actor_role="tenant_admin")
    with tenant_context_scope(ctx):
        assert require_current_tenant() == ctx

    assert get_current_tenant() is None


def test_policy_decision_contract() -> None:
    decision = PolicyDecision(
        outcome=PolicyOutcome.REQUIRE_APPROVAL,
        reasons=("Amount exceeds threshold",),
        rule_ids=("threshold_check",),
    )
    assert decision.outcome == PolicyOutcome.REQUIRE_APPROVAL
    assert decision.reasons == ("Amount exceeds threshold",)


def test_database_mixins_define_expected_columns() -> None:
    class _SampleTenantModel(Base, TenantMixin, TimestampMixin):
        __tablename__ = "sample_tenant_models"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)

    columns = _SampleTenantModel.__table__.columns
    assert "tenant_id" in columns
    assert columns["tenant_id"].nullable is False
    assert "created_at" in columns
    assert "updated_at" in columns
