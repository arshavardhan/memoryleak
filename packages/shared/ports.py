"""Ports (LLD section 4 and contract section 8): every storage and model dependency is a Protocol."""

from __future__ import annotations

import builtins
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel

from shared.models import (
    Dependency,
    Event,
    FactVersion,
    FaultSpec,
    MemoryActivity,
    Pricing,
    RootCauseReport,
    Run,
    RunStatus,
    Scope,
    SearchResult,
    Usage,
    VersionMeta,
)


class RunRepository(Protocol):
    def create(
        self, project_id: str, task: str, faults: list[FaultSpec], is_sandbox: bool, *, require_approval: bool = False
    ) -> UUID: ...
    def get(self, run_id: UUID) -> Run | None: ...
    def list(self, project_id: str, limit: int = 50) -> list[Run]: ...
    def finish(self, run_id: UUID, status: RunStatus) -> None: ...
    def set_awaiting_approval(self, run_id: UUID, awaiting: bool) -> None: ...
    def reopen(self, run_id: UUID) -> None: ...
    def request_cancel(self, run_id: UUID) -> None: ...
    def heartbeat(self, run_ids: builtins.list[UUID]) -> None: ...
    def stale_running(self, older_than: datetime) -> builtins.list[Run]: ...
    def set_root_cause(self, run_id: UUID, report: RootCauseReport) -> None: ...


class EventRepository(Protocol):
    def append(self, event: Event) -> Event: ...
    def list(self, run_id: UUID, after_sequence: int | None = None) -> list[Event]: ...
    def get(self, event_id: UUID) -> Event | None: ...
    def dependencies(self, run_id: UUID) -> builtins.list[Dependency]: ...
    def add_flag(self, event_id: UUID, flag: str, reason: str) -> Event: ...


class PricingRepository(Protocol):
    def get(self, model_name: str) -> Pricing | None: ...


class MemoryRepository(Protocol):
    def upsert_version(
        self, scope: Scope, fact_key: str, content: str, embedding: list[float], meta: VersionMeta
    ) -> FactVersion: ...
    def active_version(self, scope: Scope, fact_key: str) -> FactVersion | None: ...
    def vector_search(self, scope: Scope, embedding: list[float], k: int) -> list[tuple[FactVersion, int]]: ...
    def keyword_search(self, scope: Scope, query: str, k: int) -> list[tuple[FactVersion, int]]: ...
    def history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]: ...
    def log_activity(self, activity: MemoryActivity) -> None: ...
    def similarities(self, scope: Scope, embedding: list[float], version_ids: list[UUID]) -> dict[UUID, float]: ...


class ChatModel(Protocol):
    def complete_json(
        self, messages: list[dict[str, Any]], schema: type[BaseModel]
    ) -> tuple[BaseModel, Usage | None, str]: ...


class EmbeddingProvider(Protocol):
    @property
    def model_name(self) -> str: ...
    @property
    def dimensions(self) -> int: ...
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class EventRecorder(Protocol):
    def record(self, event: Event) -> Event: ...


class MemoryService(Protocol):
    def save_fact(
        self,
        scope: Scope,
        fact_key: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        *,
        expires_at: datetime | None = None,
    ) -> FactVersion: ...
    def search(
        self,
        scope: Scope,
        query: str,
        limit: int = 5,
        *,
        filter: dict[str, Any] | None = None,
        threshold: float | None = None,
        include_forgotten: bool = False,
    ) -> list[SearchResult]: ...
    def get_history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]: ...
    @property
    def is_fallback(self) -> bool: ...
