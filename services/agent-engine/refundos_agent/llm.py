"""LLM provider abstraction with strict Pydantic validation and deterministic mock."""

import json
from enum import StrEnum
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class IntentType(StrEnum):
    """Supported customer/support agent workflow intents."""

    REFUND_REQUEST = "refund_request"
    POLICY_EXPLANATION = "policy_explanation"
    EVIDENCE_SUBMISSION = "evidence_submission"
    REFUND_STATUS = "refund_status"
    GENERAL_SUPPORT = "general_support"


class IntentClassification(BaseModel):
    """Strict structured output for intent classification (forbids extra fields)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: IntentType
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = Field(min_length=1, max_length=500)


class ExplanationOutput(BaseModel):
    """Strict structured output for customer-facing policy/status explanations."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: str = Field(min_length=1, max_length=2000)
    next_steps: list[str] = Field(default_factory=list)


class LLMError(Exception):
    """Base error for LLM provider failures."""


class LLMTimeoutError(LLMError):
    """Raised when an LLM call times out."""


class LLMOutputError(LLMError):
    """Raised when an LLM returns malformed or schema-invalid output."""


class LLMProvider(Protocol):
    """Protocol for LLM providers used by the LangGraph workflow."""

    async def classify_intent(
        self,
        *,
        message: str,
        has_active_refund: bool,
    ) -> IntentClassification:
        """Classify user message into a bounded IntentType."""
        ...

    async def generate_explanation(self, *, context_summary: str) -> ExplanationOutput:
        """Generate a grounded customer explanation from verified MCP facts."""
        ...


class DeterministicMockLLMProvider:
    """Offline deterministic LLM provider for tests and local development without API keys."""

    async def classify_intent(
        self,
        *,
        message: str,
        has_active_refund: bool,
    ) -> IntentClassification:
        lower = message.lower()
        if any(kw in lower for kw in ("evidence", "photo", "receipt", "upload", "additional info")):
            return IntentClassification(
                intent=IntentType.EVIDENCE_SUBMISSION,
                confidence=0.95,
                reasoning="Message references submitting supporting evidence.",
            )
        if any(kw in lower for kw in ("status", "timeline", "where is my refund", "track")):
            return IntentClassification(
                intent=IntentType.REFUND_STATUS,
                confidence=0.95,
                reasoning="Message asks about refund status or timeline.",
            )
        if any(kw in lower for kw in ("policy", "eligible", "eligibility", "why", "window")):
            return IntentClassification(
                intent=IntentType.POLICY_EXPLANATION,
                confidence=0.9,
                reasoning="Message asks about refund policy or eligibility.",
            )
        if any(kw in lower for kw in ("refund", "return", "money back", "damaged", "defective")):
            if has_active_refund:
                return IntentClassification(
                    intent=IntentType.REFUND_STATUS,
                    confidence=0.85,
                    reasoning="Active refund exists; routing to status check.",
                )
            return IntentClassification(
                intent=IntentType.REFUND_REQUEST,
                confidence=0.92,
                reasoning="Message requests a new refund.",
            )
        return IntentClassification(
            intent=IntentType.GENERAL_SUPPORT,
            confidence=0.8,
            reasoning="General support inquiry.",
        )

    async def generate_explanation(self, *, context_summary: str) -> ExplanationOutput:
        return ExplanationOutput(
            summary=context_summary,
            next_steps=["Contact support if you need further assistance."],
        )


class OpenAICompatibleProvider:
    """OpenAI-compatible chat completions provider with timeout and strict JSON validation."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str = "gpt-4o-mini",
        timeout_seconds: float = 15.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    async def _chat_json(self, *, system_prompt: str, user_prompt: str) -> str:
        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=self._timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    resp = await client.post(
                        f"{self._base_url}/chat/completions",
                        json=payload,
                        headers=headers,
                    )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError("LLM request timed out") from exc
        except httpx.HTTPError as exc:
            raise LLMError("LLM transport error") from exc

        if resp.status_code >= 400:
            raise LLMError(f"LLM provider returned HTTP {resp.status_code}")

        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise LLMOutputError("LLM response content is not a string")
            return content
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise LLMOutputError("Malformed LLM response envelope") from exc

    async def classify_intent(
        self,
        *,
        message: str,
        has_active_refund: bool,
    ) -> IntentClassification:
        raw = await self._chat_json(
            system_prompt=(
                "Classify the user message into JSON with keys: "
                "intent (refund_request|policy_explanation|evidence_submission|"
                "refund_status|general_support), confidence (0..1), reasoning."
            ),
            user_prompt=f"has_active_refund={has_active_refund}\nmessage={message}",
        )
        try:
            return IntentClassification.model_validate_json(raw)
        except ValidationError as exc:
            raise LLMOutputError("Invalid intent classification JSON from LLM") from exc

    async def generate_explanation(self, *, context_summary: str) -> ExplanationOutput:
        raw = await self._chat_json(
            system_prompt=(
                "Summarize the verified refund/order facts in JSON with keys: "
                "summary (string), next_steps (list of strings). Never invent facts."
            ),
            user_prompt=context_summary,
        )
        try:
            return ExplanationOutput.model_validate_json(raw)
        except ValidationError as exc:
            raise LLMOutputError("Invalid explanation JSON from LLM") from exc
