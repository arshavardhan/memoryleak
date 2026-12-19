"""Evaluation models: a per-run scorecard and a benchmark report."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from shared.models import RunStatus


class GroundTruth(BaseModel):
    """What a correct answer looks like for one run's task (supplied by the caller)."""

    facts: dict[str, str]  # fact_key -> true value, e.g. "scooter:volta-x1:range_km" -> "115"
    best_choice: str | None  # the pick the selection rule makes, if any
    comparison_fields: list[str]  # required for every scooter considered
    detail_fields: list[str]  # required for the recommended scooter


class Thresholds(BaseModel):
    min_quality_score: float = Field(default=90.0, ge=0, le=100)
    min_healthy_pass_rate: float = Field(default=1.0, ge=0, le=1)
    min_detection_rate: float = Field(default=1.0, ge=0, le=1)
    min_root_cause_accuracy: float = Field(default=1.0, ge=0, le=1)


class RunScore(BaseModel):
    run_id: UUID
    status: RunStatus
    is_sandbox: bool
    fault_kinds: list[str]
    # answer quality (None when the run never produced an answer)
    claim_accuracy: float | None  # claims equal to the dataset value / all claims
    grounding_rate: float | None  # claims copied exactly from a retrieved fact / all claims
    coverage: float | None  # required claims present / required claims
    retrieval_recall: float | None  # required facts that memory search returned / required facts
    decision_correct: bool | None  # recommendation == the selection rule's pick
    # observability quality
    trace_integrity: float  # trace checks passed / checks run
    derived_links: int  # links rebuilt from recorded results because they were not recorded
    # fault handling (sandbox runs only)
    fault_detected: bool | None
    root_cause_correct: bool | None
    root_cause_confidence: Literal["confirmed", "suspected", "none"] | None
    # cost and speed (None = unavailable)
    duration_ms: int | None
    llm_calls: int
    retries: int
    total_tokens: int | None
    # step validation (gates): attempts per gated step, and whether every gate passed first time
    step_attempts: dict[str, int] = {}
    gate_rejections: int = 0
    first_pass: bool | None = None  # None: the run recorded no gate
    memory_drift: int = 0  # retrieved facts whose sandbox value differs from the baseline
    # verdict
    quality_score: float  # 0-100, see docs/evaluation.md
    passed: bool
    issues: list[str]


class KindResult(BaseModel):
    runs: int
    detected: int
    root_cause_correct: int


class EvalSummary(BaseModel):
    healthy_runs: int
    healthy_pass_rate: float | None
    mean_quality_score: float | None
    mean_claim_accuracy: float | None
    decision_accuracy: float | None
    mean_grounding_rate: float | None
    fault_runs: int
    detection_rate: float | None
    root_cause_accuracy: float | None
    per_fault: dict[str, KindResult]
    mean_trace_integrity: float | None
    latency_p50_ms: int | None
    latency_p95_ms: int | None
    mean_tokens_per_run: float | None
    total_retries: int
    first_pass_rate: float | None = None  # healthy runs whose every gate passed on attempt 1
    mean_step_attempts: float | None = None  # healthy runs: mean attempts per gated step
    passed: bool
    failures: list[str]


class EvalReport(BaseModel):
    started_at: datetime
    finished_at: datetime
    chat_model: str
    embedding_model: str
    llm_endpoint: str
    thresholds: Thresholds
    summary: EvalSummary
    runs: list[RunScore]
