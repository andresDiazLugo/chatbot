"""Application settings, read from environment variables and validated at startup.

A missing or invalid value stops the application before it serves any request.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["local", "test", "staging", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_url: PostgresDsn

    # WhatsApp Cloud API (the platform's own Meta app and number for the MVP).
    # The webhook answers 503 until the secret and verify token are set.
    whatsapp_app_secret: SecretStr | None = None
    whatsapp_verify_token: SecretStr | None = None
    whatsapp_access_token: SecretStr | None = None
    whatsapp_graph_url: HttpUrl = HttpUrl("https://graph.facebook.com/v26.0")

    # Language model (ADR-0009). Without a key, the agent path answers with a placeholder.
    openai_api_key: SecretStr | None = None
    llm_model: str = "gpt-6-luna"
    llm_base_url: HttpUrl | None = None  # None: OpenAI's default
    llm_timeout_seconds: float = 30.0

    # Brute-force throttles for authentication (docs: backend/README.md).
    auth_login_account_max_failures: int = Field(5, ge=1)
    auth_login_account_block_seconds: int = Field(60, ge=1)
    auth_login_account_max_block_seconds: int = Field(3600, ge=1)
    auth_login_ip_max_failures: int = Field(30, ge=1)
    auth_login_ip_window_seconds: int = Field(900, ge=1)
    auth_login_ip_block_seconds: int = Field(900, ge=1)
    auth_register_ip_per_hour: int = Field(10, ge=1)
    auth_forgot_ip_per_hour: int = Field(10, ge=1)
    auth_forgot_account_per_hour: int = Field(3, ge=1)

    # Email (SMTP). The defaults point to Mailpit from docker-compose.yml.
    smtp_host: str = "localhost"
    smtp_port: int = Field(1025, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str = "MicroHub <no-reply@microhub.local>"
    smtp_starttls: bool = False

    # The web dashboard: where email links point, and which origins may call the API.
    public_web_url: HttpUrl = HttpUrl("http://localhost:5173")
    web_origins: list[str] = ["http://localhost:5173"]
    trusted_proxy_ips: list[str] = []

    # Web chat widget (public API and script).
    widget_dist_dir: Path = Path("../widget/dist")  # where `npm run build` writes widget.js
    widget_reply_timeout_seconds: float = Field(25.0, gt=0)
    widget_ip_per_minute: int = Field(120, ge=1)
    widget_visitor_per_minute: int = Field(15, ge=1)
    widget_new_visitors_per_ip_per_hour: int = Field(10, ge=1)
    widget_new_visitors_per_channel_per_day: int = Field(500, ge=1)

    # Page knowledge (the page analyzer).
    knowledge_analyses_per_hour: int = Field(20, ge=1)  # per workspace
    knowledge_fetch_timeout_seconds: float = Field(10.0, gt=0)
    knowledge_max_page_bytes: int = Field(2 * 1024 * 1024, ge=1024)
    knowledge_max_sections: int = Field(8, ge=1, le=20)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
