"""DEV-ONLY STAND-IN for the backend's `shared.Settings` (contract section 6)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    MEMORY_LEAK_HOME: Path = Path("~/.memoryleak").expanduser()
    DATABASE_PATH: Path | None = None
    LLM_BASE_URL: str | None = None
    LLM_API_KEY: str | None = None
    CHAT_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIMENSIONS: int = 1536
    MEMORY_BACKEND: Literal["sqlite", "in_memory"] = "sqlite"
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000
    DEFAULT_PROJECT_ID: str = "demo"
    MAX_PAYLOAD_CHARS: int = 20000

    @field_validator("API_HOST")
    @classmethod
    def _localhost_only(cls, value: str) -> str:
        if value != "127.0.0.1":
            raise ValueError("API_HOST must be 127.0.0.1")
        return value
