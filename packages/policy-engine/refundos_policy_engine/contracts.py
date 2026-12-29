"""Deterministic policy engine contracts for RefundOS.

Rule evaluation implementations are added in Phase 3; this module defines
the core decision types and evaluator protocol.
"""

from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict


class PolicyOutcome(StrEnum):
    """Structured outcome returned by deterministic policy evaluation."""

    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"
    NEEDS_INFO = "needs_info"


class PolicyDecision(BaseModel):
    """Immutable audit-ready policy decision."""

    model_config = ConfigDict(frozen=True)

    outcome: PolicyOutcome
    reasons: tuple[str, ...] = ()
    rule_ids: tuple[str, ...] = ()


class PolicyEvaluator(Protocol):
    """Protocol for deterministic policy evaluators."""

    def evaluate(self, facts: Any) -> PolicyDecision:
        """Evaluate domain facts and return a structured PolicyDecision."""
        ...
