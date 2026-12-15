"""Application settings, read from environment variables and validated at startup.

A missing or invalid value stops the application before it serves any request.
"""

from functools import lru_cache
from typing import Literal

from pydantic import PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["local", "test", "staging", "production"] = "local"
    database_url: PostgresDsn


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
