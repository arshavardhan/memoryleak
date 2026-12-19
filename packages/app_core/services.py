"""Application services: the only place REST, MCP and CLI get behaviour from."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from uuid import UUID

from app_core.models import Explanation, RunDetail, RunSummary
from causal_analysis.labels import describe
from shared.errors import NotFound, ValidationFailed
from shared.models import (
    Dependency,
    Event,
    FactVersion,
    FaultSpec,
    Pricing,
    ReplayTimeline,
    RootCauseReport,
    Run,
    RunAnalytics,
    RunGraph,
    RunStatus,
    Scope,
    SearchResult,
)
from shared.ports import EventRepository, MemoryService, RunRepository

log = logging.getLogger(__name__)

Analyze = Callable[[Run, list[Event], list[Dependency]], RootCauseReport]
BuildGraph = Callable[[list[Event], list[Dependency], RootCauseReport | None], RunGraph]
BuildReplay = Callable[[Run, list[Event]], ReplayTimeline]
Analytics = Callable[[Run, list[Event], Callable[[str], Pricing | None]], RunAnalytics]

MAX_TASK_CHARS = 2000
MAX_FAULTS = 5


class RunService:
    """Starts runs in a bounded worker pool and stores the root cause when each run ends."""

    def __init__(
        self,
        runs: RunRepository,
        events: EventRepository,
        execute: Callable[[UUID], None],
        analyze: Analyze,
        *,
        default_project: str,
        default_task: str,
        max_workers: int = 2,
    ) -> None:
        self._runs = runs
        self._events = events
        self._execute = execute
        self._analyze = analyze
        self._default_project = default_project
        self._default_task = default_task
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="memoryleak-run")
        self._futures: dict[UUID, Future[None]] = {}
        self._lock = threading.Lock()

    def start(
        self, task: str | None = None, faults: list[FaultSpec] | None = None, project_id: str | None = None
    ) -> UUID:
        task = (task or "").strip() or self._default_task
        faults = list(faults or [])
        if len(task) > MAX_TASK_CHARS:
            raise ValidationFailed(f"task exceeds {MAX_TASK_CHARS} characters")
        if len(faults) > MAX_FAULTS:
            raise ValidationFailed(f"at most {MAX_FAULTS} faults per run")
        run_id = self._runs.create(project_id or self._default_project, task, faults, is_sandbox=bool(faults))
        with self._lock:
            self._futures[run_id] = self._pool.submit(self._run_and_analyze, run_id)
        return run_id

    def inject_failure(self, run_id: UUID, faults: list[FaultSpec]) -> UUID:
        """Always a NEW sandbox run with the original task; the original run is untouched."""
        if not faults:
            raise ValidationFailed("inject-failure needs at least one fault")
        original = self._runs.get(run_id)
        if original is None:
            raise NotFound(f"run {run_id} not found")
        return self.start(original.task, faults, original.project_id)

    def flag_event(self, event_id: UUID, reason: str) -> Event:
        reason = reason.strip()
        if not reason:
            raise ValidationFailed("a reason is required to flag an event")
        event = self._events.add_flag(event_id, "manual", reason)
        run = self._runs.get(event.run_id)
        if run is not None and run.status is not RunStatus.RUNNING:
            self.analyze(run.run_id)  # a manual flag can change the root cause
        return event

    def analyze(self, run_id: UUID) -> RootCauseReport:
        run = self._runs.get(run_id)
        if run is None:
            raise NotFound(f"run {run_id} not found")
        report = self._analyze(run, self._events.list(run_id), self._events.dependencies(run_id))
        self._runs.set_root_cause(run_id, report)
        return report

    def wait(self, run_id: UUID, timeout: float | None = None) -> None:
        with self._lock:
            future = self._futures.get(run_id)
        if future is not None:
            future.result(timeout=timeout)

    def shutdown(self, wait: bool = True) -> None:
        self._pool.shutdown(wait=wait)

    def _run_and_analyze(self, run_id: UUID) -> None:
        try:
            self._execute(run_id)  # run_workflow never raises; it records errors as events
        finally:
            try:
                self.analyze(run_id)
            except Exception:
                log.exception("root-cause analysis failed for run %s", run_id)
            with self._lock:
                self._futures.pop(run_id, None)


class QueryService:
    """Read side: loads data through repositories and calls the pure analysis functions."""

    def __init__(
        self,
        runs: RunRepository,
        events: EventRepository,
        pricing: Callable[[str], Pricing | None],
        *,
        build_graph: BuildGraph,
        build_replay: BuildReplay,
        run_analytics: Analytics,
        default_project: str,
    ) -> None:
        self._runs = runs
        self._events = events
        self._pricing = pricing
        self._build_graph = build_graph
        self._build_replay = build_replay
        self._run_analytics = run_analytics
        self._default_project = default_project

    def _run(self, run_id: UUID) -> Run:
        run = self._runs.get(run_id)
        if run is None:
            raise NotFound(f"run {run_id} not found")
        return run

    def run_record(self, run_id: UUID) -> Run:
        """The stored run row only (cheap; used by the WebSocket tail)."""
        return self._run(run_id)

    def _summary(self, run: Run, events: list[Event]) -> RunSummary:
        a = self._run_analytics(run, events, self._pricing)
        total = a.input_tokens + a.output_tokens if a.input_tokens is not None and a.output_tokens is not None else None
        return RunSummary(
            run_id=run.run_id,
            project_id=run.project_id,
            task=run.task,
            status=run.status,
            is_sandbox=run.is_sandbox,
            faults=run.faults,
            started_at=run.started_at,
            ended_at=run.ended_at,
            duration_ms=a.duration_ms,
            total_tokens=total,
            estimated_cost_usd=a.estimated_cost_usd,
            root_cause_event_id=run.root_cause.root_cause_event_id if run.root_cause else None,
            event_count=len(events),
        )

    def list_runs(self, limit: int = 50, project_id: str | None = None) -> list[RunSummary]:
        if not 1 <= limit <= 200:
            raise ValidationFailed("limit must be between 1 and 200")
        runs = self._runs.list(project_id or self._default_project, limit)
        return [self._summary(r, self._events.list(r.run_id)) for r in runs]

    def get_run(self, run_id: UUID) -> RunDetail:
        run = self._run(run_id)
        summary = self._summary(run, self._events.list(run_id))
        return RunDetail(**summary.model_dump(), root_cause=run.root_cause)

    def latest_run_id(self, project_id: str | None = None, *, failed_only: bool = False) -> UUID:
        for run in self._runs.list(project_id or self._default_project, 200):
            if not failed_only or run.status is RunStatus.FAILED:
                return run.run_id
        raise NotFound("no failed runs yet" if failed_only else "no runs yet")

    def list_events(self, run_id: UUID, after_sequence: int | None = None) -> list[Event]:
        self._run(run_id)
        return self._events.list(run_id, after_sequence)

    def get_event(self, event_id: UUID) -> Event:
        event = self._events.get(event_id)
        if event is None:
            raise NotFound(f"event {event_id} not found")
        return event

    def get_graph(self, run_id: UUID) -> RunGraph:
        run = self._run(run_id)
        return self._build_graph(self._events.list(run_id), self._events.dependencies(run_id), run.root_cause)

    def get_replay(self, run_id: UUID, from_step: int | None = None, to_step: int | None = None) -> ReplayTimeline:
        run = self._run(run_id)
        timeline = self._build_replay(run, self._events.list(run_id))
        if from_step is None and to_step is None:
            return timeline
        lo = max(from_step or 0, 0)
        hi = to_step if to_step is not None else len(timeline.steps) - 1
        if hi < lo:
            raise ValidationFailed("to_step must be >= from_step")
        return timeline.model_copy(update={"steps": [s for s in timeline.steps if lo <= s.index <= hi]})

    def get_analytics(self, run_id: UUID) -> RunAnalytics:
        run = self._run(run_id)
        return self._run_analytics(run, self._events.list(run_id), self._pricing)

    def explain_failure(self, run_id: UUID) -> Explanation:
        run = self._run(run_id)
        report = run.root_cause
        events = {e.event_id: e for e in self._events.list(run_id)}
        short = str(run_id)[:8]
        if run.status is RunStatus.RUNNING:
            return Explanation(
                run_id=run_id,
                status=run.status,
                confidence=None,
                root_cause_event_id=None,
                root_cause=None,
                reason="The run is still in progress.",
                evidence=[],
                impact_path=[],
                affected_count=0,
                text=f"Run {short} is still running; ask again when it has finished.",
            )
        if report is None:
            return Explanation(
                run_id=run_id,
                status=run.status,
                confidence=None,
                root_cause_event_id=None,
                root_cause=None,
                reason="No analysis has been stored for this run.",
                evidence=[],
                impact_path=[],
                affected_count=0,
                text=f"Run {short} {run.status.value}, but no root-cause analysis is stored for it yet.",
            )
        root = events.get(report.root_cause_event_id) if report.root_cause_event_id else None
        path = [describe(events[i]) for i in report.impact_path if i in events]
        if report.confidence == "none":
            text = f"Run {short} {run.status.value}. {report.reason}"
        else:
            lines = [
                f"Run {short} {run.status.value}.",
                f"Root cause ({report.confidence}): {describe(root) if root else report.root_cause_event_id}.",
                report.reason,
            ]
            if path:
                lines.append("Impact path: " + " → ".join(path) + ".")
            lines += ["Evidence:", *[f"- {e}" for e in report.evidence if not e.startswith("impact path: ")]]
            text = "\n".join(lines)
        return Explanation(
            run_id=run_id,
            status=run.status,
            confidence=report.confidence,
            root_cause_event_id=report.root_cause_event_id,
            root_cause=describe(root) if root else None,
            reason=report.reason,
            evidence=report.evidence,
            impact_path=path,
            affected_count=len(report.affected_event_ids),
            text=text,
        )


class MemoryQueryService:
    """Read-only access to memory from outside the agents (search and history)."""

    def __init__(self, memory: MemoryService, validate_scope: Callable[[Scope], Scope]) -> None:
        self._memory = memory
        self._validate = validate_scope

    def search(self, scope: Scope, query: str, limit: int = 5) -> list[SearchResult]:
        return self._memory.search(self._validate(scope), query, limit)

    def history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]:
        versions = self._memory.get_history(self._validate(scope), fact_id)
        if not versions:
            raise NotFound(f"fact {fact_id} not found in scope {scope.project_id}:{scope.user_id or ''}")
        return versions
