"""Scores runs and runs the benchmark (`memoryleak eval`) through the normal RunService."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

from agent_runtime.dataset import COMPARISON_FIELDS, DETAIL_FIELDS, FACT_FIELDS, Dataset, fact_key
from app_core.services import RunService
from evaluation import EvalReport, GroundTruth, RunScore, Thresholds, score_run, summarize
from shared.errors import NotFound, ValidationFailed
from shared.models import FaultKind, FaultSpec
from shared.ports import EventRepository, RunRepository
from shared.settings import Settings

DEFAULT_FAULTS: tuple[FaultSpec, ...] = (
    FaultSpec(kind=FaultKind.MEMORY_POISON, target_agent="research"),
    FaultSpec(kind=FaultKind.TOOL_ERROR, target_agent="research"),
    FaultSpec(kind=FaultKind.CORRUPT_STATE, target_agent="research"),
    FaultSpec(kind=FaultKind.WRONG_OUTPUT, target_agent="analysis"),
    FaultSpec(kind=FaultKind.VALIDATION_FAILURE, target_agent="validator"),
    FaultSpec(kind=FaultKind.PROMPT_INJECTION, target_agent="research"),
)


def ground_truth(dataset: Dataset, task: str) -> GroundTruth:
    best = dataset.right_answer(dataset.budget_for(task))
    return GroundTruth(
        facts={fact_key(s.slug, f): s.value(f) for s in dataset.scooters for f in FACT_FIELDS},
        best_choice=best.slug if best else None,
        comparison_fields=list(COMPARISON_FIELDS),
        detail_fields=list(DETAIL_FIELDS),
    )


class EvaluationService:
    def __init__(
        self,
        runs: RunRepository,
        events: EventRepository,
        run_service: RunService,
        dataset: Callable[[], Dataset],
        settings: Settings,
    ) -> None:
        self._runs = runs
        self._events = events
        self._run_service = run_service
        self._dataset = dataset
        self._settings = settings

    def score(self, run_id: UUID) -> RunScore:
        run = self._runs.get(run_id)
        if run is None:
            raise NotFound(f"run {run_id} not found")
        return score_run(
            run,
            self._events.list(run_id),
            self._events.dependencies(run_id),
            run.root_cause,
            ground_truth(self._dataset(), run.task),
        )

    def benchmark(
        self,
        *,
        healthy_runs: int = 5,
        fault_repeats: int = 1,
        faults: tuple[FaultSpec, ...] = DEFAULT_FAULTS,
        thresholds: Thresholds | None = None,
        timeout_s: float = 900.0,
        on_run: Callable[[RunScore], None] | None = None,
    ) -> EvalReport:
        if not 0 <= healthy_runs <= 50 or not 0 <= fault_repeats <= 20 or healthy_runs + fault_repeats == 0:
            raise ValidationFailed("choose 0-50 healthy runs and 0-20 repeats per fault (at least one run)")
        started = datetime.now(UTC)
        plan: list[list[FaultSpec]] = [[] for _ in range(healthy_runs)]
        plan += [[f] for _ in range(fault_repeats) for f in faults]
        scores: list[RunScore] = []
        for spec in plan:  # one at a time: stable latency numbers, no load on a local model
            run_id = self._run_service.start(None, spec)
            self._run_service.wait(run_id, timeout_s)
            result = self.score(run_id)
            scores.append(result)
            if on_run is not None:
                on_run(result)
        t = thresholds or Thresholds()
        endpoint = self._settings.LLM_BASE_URL or "https://api.openai.com/v1"
        report = EvalReport(
            started_at=started,
            finished_at=datetime.now(UTC),
            chat_model=self._settings.CHAT_MODEL,
            embedding_model=self._settings.EMBEDDING_MODEL,
            llm_endpoint=urlparse(endpoint).netloc or endpoint,
            thresholds=t,
            summary=summarize(scores, t),
            runs=scores,
        )
        self._save(report)
        return report

    def _save(self, report: EvalReport) -> Path:
        folder = self._settings.ensure_home() / "evals"
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / f"eval-{report.started_at:%Y%m%dT%H%M%SZ}.json"
        path.write_text(json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8")
        return path

    def latest_report(self) -> EvalReport:
        folder = self._settings.MEMORY_LEAK_HOME / "evals"
        files = sorted(folder.glob("eval-*.json")) if folder.exists() else []
        if not files:
            raise NotFound("no evaluation has been run yet (memoryleak eval)")
        return EvalReport.model_validate_json(files[-1].read_text(encoding="utf-8"))
