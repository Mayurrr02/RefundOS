"""Environment-based configuration for the RefundOS API."""

import json
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "RefundOS API"
    app_version: str = "0.1.0"
    environment: Literal["development", "test", "staging", "production"] = Field(
        default="development", validation_alias=AliasChoices("environment", "app_env")
    )
    debug: bool = False
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    database_url: str = Field(
        ...,
        description="Async PostgreSQL connection URL (postgresql+asyncpg://...).",
    )
    redis_url: str = Field(
        ...,
        description="Redis connection URL (redis://...).",
    )

    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_echo: bool = False

    auth_token_secret: SecretStr | None = Field(
        default=None,
        description="Secret used to sign access tokens; required outside development/test.",
    )
    auth_token_algorithm: str = Field(default="HS256")
    auth_token_expire_minutes: int = Field(default=60, ge=1, le=1440)

    auth_rate_limit_enabled: bool = True
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    auth_rate_limit_ip_max_attempts: int = Field(default=20, ge=1, le=10000)
    auth_rate_limit_email_max_attempts: int = Field(default=10, ge=1, le=10000)
    metrics_auth_token: SecretStr | None = Field(
        default=None,
        description="Bearer token for GET /metrics; required in staging/production.",
    )

    smtp_host: str = ""
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_from: str = ""

    @model_validator(mode="after")
    def validate_smtp(self) -> "Settings":
        if self.smtp_host and not (self.smtp_username and self.smtp_password and self.smtp_from):
            raise ValueError("SMTP_HOST requires SMTP_USERNAME, SMTP_PASSWORD and SMTP_FROM")
        return self

    payment_provider: Literal["razorpay", "demo"] = "razorpay"

    @model_validator(mode="after")
    def guard_demo_provider(self) -> "Settings":
        if self.payment_provider == "demo" and self.environment == "production":
            raise ValueError("Simulated payments are not allowed in production")
        return self

    razorpay_key_id: str = Field(default="")
    razorpay_key_secret: SecretStr | None = Field(default=None)
    razorpay_webhook_secret: SecretStr | None = Field(default=None)

    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        """Parse CORS_ORIGINS from a JSON array string, comma-separated string, or list."""
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list")
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        raise ValueError("CORS_ORIGINS must be a list or comma-separated string")

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        """Ensure database_url is non-empty and uses an async PostgreSQL driver."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("DATABASE_URL must not be empty")
        if not cleaned.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use the postgresql+asyncpg:// scheme")
        return cleaned

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: str) -> str:
        """Ensure redis_url is non-empty and uses a Redis scheme."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("REDIS_URL must not be empty")
        if not (cleaned.startswith("redis://") or cleaned.startswith("rediss://")):
            raise ValueError("REDIS_URL must use the redis:// or rediss:// scheme")
        return cleaned

    @property
    def checkout_key_id(self) -> str | None:
        """Expose only the public sandbox key when confirmation is configured."""
        if (
            self.payment_provider == "razorpay"
            and self.razorpay_key_id.startswith("rzp_test_")
            and self.razorpay_key_secret
            and self.razorpay_webhook_secret
        ):
            return self.razorpay_key_id
        return None

    @field_validator("razorpay_key_id")
    @classmethod
    def reject_live_razorpay_keys(cls, value: str) -> str:
        """Reject live Razorpay keys; only test/sandbox mode is permitted."""
        cleaned = value.strip()
        if cleaned.startswith("rzp_live_"):
            raise ValueError("Live Razorpay keys (rzp_live_*) are prohibited")
        return cleaned

    @model_validator(mode="after")
    def validate_auth_secret(self) -> "Settings":
        """Require a strong signing key outside local and test environments."""
        if self.auth_token_secret is None:
            if self.environment in {"staging", "production"}:
                raise ValueError("AUTH_TOKEN_SECRET is required outside development/test")
            return self
        if self.environment in {
            "staging",
            "production",
        } and self.auth_token_secret.get_secret_value().startswith("local_dev_only_"):
            raise ValueError("AUTH_TOKEN_SECRET must be replaced outside development/test")
        if len(self.auth_token_secret.get_secret_value()) < 32:
            raise ValueError("AUTH_TOKEN_SECRET must contain at least 32 characters")
        return self


def get_settings() -> Settings:
    """Load and validate Settings from the environment."""
    return Settings()
