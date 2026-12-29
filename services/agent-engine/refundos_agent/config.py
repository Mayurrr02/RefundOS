"""Environment-based configuration for the RefundOS LangGraph agent engine."""

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    """Settings for LangGraph orchestration, LLM provider, MCP client, and Redis checkpoints."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    llm_provider: Literal["mock", "openai_compatible"] = "mock"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr | None = None
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = Field(default=15.0, ge=0.1, le=120.0)

    mcp_timeout_seconds: float = Field(default=10.0, ge=0.1, le=60.0)
    mcp_read_max_retries: int = Field(default=2, ge=0, le=5)
    graph_recursion_limit: int = Field(default=15, ge=3, le=50)

    redis_url: str = Field(..., description="Redis URL for tenant-scoped LangGraph checkpoints.")
    checkpoint_ttl_seconds: int = Field(default=86400, ge=60)
