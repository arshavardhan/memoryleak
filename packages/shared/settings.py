"""The one settings object (contract section 6)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCALHOST = "127.0.0.1"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    MEMORY_LEAK_HOME: Path = Path("~/.memoryleak")
    DATABASE_PATH: Path | None = None
    LLM_BASE_URL: str | None = None
    LLM_API_KEY: SecretStr | None = None
    CHAT_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIMENSIONS: int = Field(default=1536, gt=0, le=8192)
    MEMORY_BACKEND: Literal["sqlite", "in_memory"] = "sqlite"
    API_HOST: str = LOCALHOST
    API_PORT: int = Field(default=8000, gt=0, lt=65536)
    DEFAULT_PROJECT_ID: str = "demo"
    MAX_PAYLOAD_CHARS: int = Field(default=20000, ge=1000)
    LLM_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0, le=3600)  # ADR 0003: slow local models
    AGENT_MAX_ATTEMPTS: int = Field(default=2, ge=1, le=5)  # ADR 0004: attempts per gated step
    AGENT_MAX_CONCURRENCY: int = Field(default=4, ge=1, le=32)  # ADR 0004: parallel research workers
    # ADR 0005: per-run limits, fallback model, guardrails, preflight
    RUN_DEADLINE_SECONDS: float = Field(default=1800.0, gt=0, le=86400)
    RUN_MAX_LLM_CALLS: int = Field(default=12, ge=1, le=200)
    RUN_MAX_TOKENS: int = Field(default=120_000, ge=1000, le=10_000_000)
    FALLBACK_CHAT_MODEL: str | None = None  # e.g. qwen2.5:3b when CHAT_MODEL is qwen2.5:7b
    GUARDRAILS_ENABLED: bool = True
    PREFLIGHT_CHECK: bool = True

    @field_validator("API_HOST")
    @classmethod
    def _localhost_only(cls, value: str) -> str:
        if value != LOCALHOST:
            raise ValueError(f"API_HOST must be {LOCALHOST}; MEMORY LEAK never listens beyond localhost")
        return value

    @model_validator(mode="after")
    def _derive_paths(self) -> Settings:
        self.MEMORY_LEAK_HOME = self.MEMORY_LEAK_HOME.expanduser()
        if self.DATABASE_PATH is None:
            self.DATABASE_PATH = self.MEMORY_LEAK_HOME / "memoryleak.db"
        else:
            self.DATABASE_PATH = self.DATABASE_PATH.expanduser()
        return self

    @property
    def database_path(self) -> Path:
        assert self.DATABASE_PATH is not None
        return self.DATABASE_PATH

    @property
    def token_path(self) -> Path:
        return self.MEMORY_LEAK_HOME / "token"

    @property
    def checkpoint_path(self) -> Path:
        """LangGraph checkpoints (ADR 0004): a separate file, so the event store stays the record."""
        return self.MEMORY_LEAK_HOME / "checkpoints.db"

    @property
    def llm_configured(self) -> bool:
        return self.LLM_API_KEY is not None or self.LLM_BASE_URL is not None

    @property
    def api_key(self) -> str | None:
        return self.LLM_API_KEY.get_secret_value() if self.LLM_API_KEY else None

    def ensure_home(self) -> Path:
        """Create MEMORY_LEAK_HOME with permissions 700 (and tighten it if it already exists)."""
        home = self.MEMORY_LEAK_HOME
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(home, 0o700)
        self.database_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        return home
