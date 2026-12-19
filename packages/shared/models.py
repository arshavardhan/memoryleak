"""Models from contract sections 7 and 8, exactly.

`VersionMeta` and `MemoryActivity` are named by the contract's MemoryRepository port but not
defined there; their fields follow the `memory_*` tables (see docs/adr/0002).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

# --------------------------------------------------------------------- events


class EventType(str, Enum):
    RUN_STARTED = "run_started"
    RUN_COMPLETED = "run_completed"
    AGENT_STARTED = "agent_started"
    AGENT_COMPLETED = "agent_completed"
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    STATE_UPDATE = "state_update"
    MEMORY_SAVE = "memory_save"
    MEMORY_SEARCH = "memory_search"
    VALIDATION_RESULT = "validation_result"
    INJECTED_FAULT = "injected_fault"
    ERROR = "error"


class EventStatus(str, Enum):
    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    FLAGGED = "flagged"


class Usage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class Event(BaseModel):
    event_id: UUID
    schema_version: Literal["1.0"] = "1.0"
    run_id: UUID
    project_id: str
    trace_id: UUID
    sequence: int | None = None
    parent_event_id: UUID | None = None
    caused_by_event_ids: list[UUID] = []
    event_type: EventType
    status: EventStatus
    agent_name: str | None = None
    node_name: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    input_payload: dict[str, Any] | None = None
    output_payload: dict[str, Any] | None = None
    tool_name: str | None = None
    model_name: str | None = None
    usage: Usage | None = None
    error_type: str | None = None
    error_message: str | None = None
    flags: list[str] = []
    is_injected: bool = False
    metadata: dict[str, Any] = {}


class RunStatus(str, Enum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Dependency(BaseModel):
    event_id: UUID
    depends_on_event_id: UUID
    kind: Literal["parent", "consumed"]


class Pricing(BaseModel):
    model_name: str
    input_usd_per_1m: float
    output_usd_per_1m: float
    version: str
    effective_date: str
    source_url: str


# ---------------------------------------------------------------------- faults


class FaultKind(str, Enum):
    WRONG_OUTPUT = "wrong_output"
    TOOL_ERROR = "tool_error"
    CORRUPT_STATE = "corrupt_state"
    VALIDATION_FAILURE = "validation_failure"
    MEMORY_POISON = "memory_poison"
    PROMPT_INJECTION = "prompt_injection"  # ADR 0005: instruction text planted in a fact


AgentName = Literal["planner", "research", "analysis", "validator"]


class FaultSpec(BaseModel):
    kind: FaultKind
    target_agent: AgentName
    params: dict[str, Any] = {}


# ---------------------------------------------------------------------- memory


class Scope(BaseModel):
    project_id: str
    user_id: str | None = None


class FactVersion(BaseModel):
    fact_id: UUID
    version_id: UUID
    fact_key: str
    version: int
    content: str
    metadata: dict[str, Any]
    is_active: bool
    created_by_agent: str | None
    source_run_id: UUID | None
    source_event_id: UUID | None
    embedding_model: str | None
    created_at: datetime


class SearchResult(BaseModel):
    fact: FactVersion
    score: float
    vector_rank: int | None
    keyword_rank: int | None
    similarity: float | None = None  # ADR 0004: cosine similarity to the query (0-1), when known


class VersionMeta(BaseModel):
    """ASSUMED (named by the MemoryRepository port, not defined in the contract)."""

    created_by_agent: str | None = None
    source_run_id: UUID | None = None
    source_event_id: UUID | None = None
    embedding_model: str | None = None
    metadata: dict[str, Any] = {}


class MemoryActivity(BaseModel):
    """ASSUMED: one row of `memory_activities` (columns from the contract's table)."""

    id: UUID
    project_id: str
    user_id: str | None = None
    activity_type: Literal["save", "search"]
    run_id: UUID | None = None
    event_id: UUID | None = None
    agent_name: str | None = None
    query: str | None = None
    fact_version_ids: list[UUID] = []
    ranking: list[dict[str, Any]] = []
    created_at: datetime


# -------------------------------------------------------------------- analysis


class FactSummary(BaseModel):
    """One fact in a memory scope, as the memory ledger lists it (ADR 0006)."""

    fact: FactVersion  # the active version
    versions: int
    updated_at: datetime


class RootCauseReport(BaseModel):
    run_id: UUID
    root_cause_event_id: UUID | None
    confidence: Literal["confirmed", "suspected", "none"]
    reason: str
    evidence: list[str]
    affected_event_ids: list[UUID]
    impact_path: list[UUID]


# ---------------------------------------------------------------- ADR 0006: dashboard read models


class Saving(BaseModel):
    """Tokens (and cost, when priced) not spent because recorded work was reused."""

    id: UUID
    project_id: str
    run_id: UUID
    kind: Literal["replay", "resume"]
    tokens: int
    cost_usd: float | None
    created_at: datetime


class RootCauseSummary(BaseModel):
    """A one-line title and a sentence a person can read, built from the RootCauseReport (no LLM)."""

    title: str
    description: str
    confidence: Literal["confirmed", "suspected", "none"]
    root_cause_event_id: UUID | None
    root_agent: str | None
    fault_kind: str | None  # when the root is an injected fault
    affected_steps: int  # distinct steps (nodes) downstream of the root


class ImpactStage(BaseModel):
    stage: Literal["root_cause", "direct_impact", "downstream_impact"]
    event_id: UUID
    sequence: int | None
    node: str | None
    title: str
    detail: str


class FailureImpact(BaseModel):
    run_id: UUID
    summary: RootCauseSummary | None
    stages: list[ImpactStage]
    affected_event_ids: list[UUID]


class EventRef(BaseModel):
    event_id: UUID
    sequence: int | None
    event_type: EventType
    label: str


class MemoryInfo(BaseModel):
    fact_key: str | None
    fact_id: UUID | None
    version_id: UUID | None
    version: int | None
    scope: dict[str, Any] | None
    value: str | None
    original_value: Any = None  # when a fault changed it
    injected_value: Any = None
    diverges_from_baseline: dict[str, Any] | None = None
    results: list[dict[str, Any]] = []  # memory_search: what came back, in rank order


class EventDetail(BaseModel):
    event: Event
    label: str
    step_index: int  # 1-based position in the run
    step_count: int
    duration_ms: int | None
    is_root_cause: bool
    on_impact_path: bool
    parent: EventRef | None
    caused_by: list[EventRef]
    consumed_by: list[EventRef]
    children: list[EventRef]
    memory: MemoryInfo | None


class LineageVersion(BaseModel):
    version_id: UUID | None
    version: int | None
    value: str | None
    saved_by_event_id: UUID
    agent: str | None
    injected: bool
    diverges_from_baseline: bool


class LineageUse(BaseModel):
    event_id: UUID
    sequence: int | None
    agent: str | None
    query: str | None
    rank: int | None


class FactLineage(BaseModel):
    fact_key: str
    fact_id: UUID | None
    versions: list[LineageVersion]
    retrieved_by: list[LineageUse]
    consumed_by: list[EventRef]  # agent completions that consumed a search returning this fact
    claimed_value: str | None  # what the final report claimed for it, if it did
    blocked_by_guardrail: bool
    on_impact_path: bool


class RunLineage(BaseModel):
    run_id: UUID
    facts: list[FactLineage]


class Run(BaseModel):
    run_id: UUID
    project_id: str
    task: str
    status: RunStatus
    is_sandbox: bool
    faults: list[FaultSpec] = []
    started_at: datetime
    ended_at: datetime | None = None
    root_cause: RootCauseReport | None = None
    require_approval: bool = False  # ADR 0004: pause before the validator for a person to decide
    awaiting_approval: bool = False  # ADR 0004: paused (status stays "running") until approve/reject
    cancel_requested: bool = False  # ADR 0005: a person asked to stop it
    heartbeat_at: datetime | None = None  # ADR 0005: last sign of life from the process running it


class GraphNode(BaseModel):
    id: str
    event_id: UUID
    kind: Literal["agent", "tool", "memory_save", "memory_search", "validation", "fault"]
    label: str
    agent_name: str | None
    status: EventStatus
    sequence: int
    flags: list[str]
    is_root_cause: bool
    on_impact_path: bool
    is_injected: bool
    llm_calls: int
    tokens: int | None


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    kind: Literal["parent", "consumed"]
    on_impact_path: bool
    derived: bool = False  # ADR 0003: read off recorded search results, not a recorded dependency
    label: str | None = None  # ADR 0006: e.g. "consumed memory (poisoned)"


class RunGraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ReplayStep(BaseModel):
    index: int
    event: Event
    state_snapshot: dict[str, Any]


class ReplayTimeline(BaseModel):
    run_id: UUID
    mode: Literal["recorded"] = "recorded"
    steps: list[ReplayStep]


class AgentMetrics(BaseModel):
    agent_name: str
    duration_ms: int | None
    llm_calls: int
    tool_calls: int
    retries: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    tool_latency_ms: int | None
    executions: int = 1  # ADR 0004: node executions merged into this row (parallel workers, retries)
    attempts: int = 1  # ADR 0004: highest attempt of this agent's step (2+ = a gate retried it)


class RunAnalytics(BaseModel):
    run_id: UUID
    duration_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    pricing_version: str | None
    per_agent: list[AgentMetrics] = Field(default_factory=list)
