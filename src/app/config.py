from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["development", "testing", "staging", "production"]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_env: AppEnv = "development"
    app_debug: bool = False

    # Infrastructure
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento"
    redis_url: str = "redis://localhost:6379/0"
    db_pool_size: int = Field(default=10, ge=1)
    db_max_overflow: int = Field(default=20, ge=0)
    http_timeout_seconds: float = Field(default=30.0, gt=0)

    # Auth (JWT & RBAC)
    jwt_secret_key: SecretStr = SecretStr("change-me-in-production-with-at-least-32-bytes")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=1440, ge=1)

    # Encryption key (Fernet base64) for per-tenant channel credentials
    channel_encryption_key: SecretStr | None = None

    # WhatsApp Cloud API (Meta) - global Tech Provider defaults/fallbacks
    whatsapp_api_version: str = "v22.0"
    whatsapp_verify_token: SecretStr = SecretStr("")
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_flows_private_key_pem: SecretStr | None = None
    whatsapp_flows_private_key_passphrase: SecretStr | None = None
    whatsapp_reminder_template_name: str = "appointment_reminder"
    whatsapp_reminder_template_lang: str = "pt_BR"

    # LLM (pydantic-ai)
    llm_model: str = "google-gla:gemini-3.5-flash-lite"
    gemini_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None

    # Orchestration & Reliability
    debounce_window_seconds: float = Field(default=3.0, ge=0.1, le=30.0)
    handoff_ttl_seconds: int = Field(default=3600, ge=60)
    wamid_idempotency_ttl_seconds: int = Field(default=86400, ge=60)

    @property
    def is_testing(self) -> bool:
        return self.app_env == "testing"

    @property
    def whatsapp_graph_base_url(self) -> str:
        return f"https://graph.facebook.com/{self.whatsapp_api_version}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
