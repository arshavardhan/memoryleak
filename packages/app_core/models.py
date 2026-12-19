"""Response models of the application layer (one schema source for REST, MCP and CLI)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from shared.models import FaultSpec, RootCauseReport, RunStatus


class RunSummary(BaseModel):
    run_id: UUID
    project_id: str
    task: str
    status: RunStatus
    is_sandbox: bool
    faults: list[FaultSpec]
    started_at: datetime
    ended_at: datetime | None
    duration_ms: int | None
    total_tokens: int | None
    estimated_cost_usd: float | None
    root_cause_event_id: UUID | None
    event_count: int
    require_approval: bool = False  # ADR 0004
    awaiting_approval: bool = False  # ADR 0004: paused before the validator; approve or reject it
    cancel_requested: bool = False  # ADR 0005


class RunDetail(RunSummary):
    root_cause: RootCauseReport | None


class RunCreated(BaseModel):
    run_id: UUID


class RunCancelAccepted(BaseModel):
    run_id: UUID
    was_awaiting_approval: bool


class RunResumed(BaseModel):
    run_id: UUID
    resumed_as: Literal["approval", "crash"]
    next_steps: list[str]


class Explanation(BaseModel):
    """A deterministic, human-readable explanation built from the RootCauseReport (no LLM)."""

    run_id: UUID
    status: RunStatus
    confidence: Literal["confirmed", "suspected", "none"] | None
    root_cause_event_id: UUID | None
    root_cause: str | None
    reason: str
    evidence: list[str]
    impact_path: list[str]
    affected_count: int
    text: str


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: str
    memory_backend: str
    memory_fallback: bool
    llm_configured: bool
    version: str


class Check(BaseModel):
    name: str
    ok: bool
    detail: str
    fix: str | None = None


class InitReport(BaseModel):
    home: str
    database: str
    token_created: bool
    schema_revision: str | None
    pricing_seeded: int
