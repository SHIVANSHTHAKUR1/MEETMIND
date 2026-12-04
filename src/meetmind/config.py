"""Application settings loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the MeetMind service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "MeetMind"
    app_version: str = "0.1.0"
    environment: str = "development"
    api_key: str = Field(default="dev-only-change-me", min_length=1)
    auth_secret_key: SecretStr | None = None
    auth_token_ttl_seconds: int = Field(default=43200, ge=300, le=86400)
    legacy_owner_email: str | None = None
    database_url: str = "sqlite:///./data/meetmind.db"
    audio_dir: str = "./data/audio"
    max_upload_mb: int = Field(default=250, gt=0)
    max_analysis_retries: int = Field(default=3, ge=0, le=10)
    dry_run: bool = True
    enable_live_email_send: bool = False
    langsmith_tracing: bool = False
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_api_key: str | None = None
    langsmith_project: str = "meetmind"
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_model: str = "openai/gpt-oss-120b"
    groq_stt_model: str = "whisper-large-v3-turbo"
    groq_stt_language: str | None = None
    openai_model: str = "gpt-6.2-sol"
    agentcall_api_key: str | None = None
    agentcall_api_url: str = "https://api.agentcall.dev"
    agentcall_bot_name: str = "MeetMind"
    smtp_host: str | None = None
    smtp_port: int = Field(default=1025, gt=0, le=65535)
    smtp_from_email: str | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = False
    smtp_timeout_sec: float = Field(default=10.0, gt=0)
    gmail_client_id: str | None = None
    gmail_client_secret: str | None = None
    gmail_refresh_token: str | None = None
    gmail_from_email: str | None = None
    gmail_timeout_sec: float = Field(default=10.0, gt=0)
    google_api_key: str | None = None
    google_api_key_1: str | None = None
    google_api_key_2: str | None = None
    google_api_key_3: str | None = None
    google_api_key_4: str | None = None
    google_api_key_5: str | None = None
    groq_api_key: str | None = None
    groq_api_key1: str | None = None
    openai_api_key: str | None = None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached application settings."""

    return Settings()
