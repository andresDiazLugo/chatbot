"""Application settings, read from environment variables and validated at startup.

A missing or invalid value stops the application before it serves any request.
"""

from functools import lru_cache
from typing import Literal

from pydantic import HttpUrl, PostgresDsn, SecretStr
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


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
