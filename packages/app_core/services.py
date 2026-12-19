"""Application services: the only place REST, MCP and CLI get behaviour from."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app_core.models import Explanation, RunCancelAccepted, RunDetail, RunResumed, RunSummary
from app_core.overview import Overview, build_overview
from causal_analysis import event_detail, failure_impact, fault_label, run_lineage, summarize_root_cause
from causal_analysis.labels import describe
from shared.errors import NotFound, ValidationFailed
from shared.models import (
    Dependency,
    Event,
    EventDetail,
    EventStatus,
    EventType,
    FactSummary,
    FactVersion,
    FailureImpact,
    FaultSpec,
    MemoryActivity,
    Pricing,
    ReplayTimeline,
    RootCauseReport,
    Run,
    RunAnalytics,
    RunGraph,
    RunLineage,
    RunStatus,
    Saving,
    Scope,
    SearchResult,
)
from shared.ports import EventRepository, MemoryService, RunRepository, SavingsRepository

log = logging.getLogger(__name__)

Analyze = Callable[[Run, list[Event], list[Dependency]], RootCauseReport]
BuildGraph = Callable[[list[Event], list[Dependency], RootCauseReport | None], RunGraph]
BuildReplay = Callable[[Run, list[Event]], ReplayTimeline]
Analytics = Callable[[Run, list[Event], Callable[[str], Pricing | None]], RunAnalytics]

MAX_TASK_CHARS = 2000
MAX_FAULTS = 5
MAX_NOTE_CHARS = 1000
MAX_SCAN = 2000  # runs scanned when filtering a list or building the overview (local scale)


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
        resume: Callable[[UUID, dict[str, Any] | None], None] | None = None,
        resume_check: Callable[[UUID], tuple[str, list[str]]] | None = None,
        abandon: Callable[[Run], None] | None = None,
        heartbeat_s: float = 15.0,
        on_resume: Callable[[UUID], object] | None = None,
    ) -> None:
        self._runs = runs
        self._events = events
        self._execute = execute
        self._analyze = analyze
        self._resume = resume
        self._resume_check = resume_check
        self._abandon = abandon
        self._on_resume = on_resume
        self._stop = threading.Event()
        self._heartbeat = threading.Thread(
            target=self._beat, args=(heartbeat_s,), name="memoryleak-heartbeat", daemon=True
        )
        self._heartbeat.start()
        self._default_project = default_project
        self._default_task = default_task
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="memoryleak-run")
        self._futures: dict[UUID, Future[None]] = {}
        self._lock = threading.Lock()

    def start(
        self,
        task: str | None = None,
        faults: list[FaultSpec] | None = None,
        project_id: str | None = None,
        *,
        require_approval: bool = False,
    ) -> UUID:
        task = (task or "").strip() or self._default_task
        faults = list(faults or [])
        if len(task) > MAX_TASK_CHARS:
            raise ValidationFailed(f"task exceeds {MAX_TASK_CHARS} characters")
        if len(faults) > MAX_FAULTS:
            raise ValidationFailed(f"at most {MAX_FAULTS} faults per run")
        if require_approval and self._resume is None:
            raise ValidationFailed("approval needs the workflow checkpointer, which is not configured")
        run_id = self._runs.create(
            project_id or self._default_project,
            task,
            faults,
            is_sandbox=bool(faults),
            require_approval=require_approval,
        )
        self._submit(run_id, lambda: self._execute(run_id))
        return run_id

    def approve(self, run_id: UUID, decision: str, note: str | None = None) -> RunResumed:
        """A person's decision on a run paused for approval: "approve" continues to the validator,
        "reject" fails the run (recorded, with the note)."""
        decision = decision.strip().lower()
        if decision not in ("approve", "reject"):
            raise ValidationFailed("decision must be 'approve' or 'reject'")
        if note is not None and len(note) > MAX_NOTE_CHARS:
            raise ValidationFailed(f"note exceeds {MAX_NOTE_CHARS} characters")
        kind, pending = self._check(run_id)
        if kind != "approval":
            raise ValidationFailed("the run is not waiting for approval")
        self._submit(run_id, lambda: self._resume_now(run_id, {"decision": decision, "note": note}))
        return RunResumed(run_id=run_id, resumed_as="approval", next_steps=pending)

    def cancel(self, run_id: UUID) -> RunCancelAccepted:
        """Ask a running (or paused) run to stop. It stops at its next node or model call and is
        recorded as failed with flag `cancelled`; it cannot be resumed afterwards."""
        run = self._runs.get(run_id)
        if run is None:
            raise NotFound(f"run {run_id} not found")
        if run.status is not RunStatus.RUNNING:
            raise ValidationFailed(f"the run already {run.status.value}")
        self._runs.request_cancel(run_id)
        with self._lock:
            busy = run_id in self._futures
        if run.awaiting_approval and not busy and self._resume is not None:
            self._submit(run_id, lambda: self._resume_now(run_id, {"decision": "cancel"}))
        return RunCancelAccepted(run_id=run_id, was_awaiting_approval=run.awaiting_approval)

    def recover_orphans(self, stale_after_s: float = 120.0) -> list[UUID]:
        """Runs left `running` by a process that stopped (no heartbeat for `stale_after_s`) are marked
        failed with an `orphaned` error, analysed, and can then be resumed from their checkpoint."""
        if self._abandon is None:
            return []
        cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_s)
        recovered: list[UUID] = []
        for run in self._runs.stale_running(cutoff):
            with self._lock:
                if run.run_id in self._futures:
                    continue
            try:
                self._abandon(run)
                self.analyze(run.run_id)
                recovered.append(run.run_id)
            except Exception:
                log.exception("could not recover orphaned run %s", run.run_id)
        return recovered

    def _beat(self, every_s: float) -> None:
        while not self._stop.wait(every_s):
            with self._lock:
                active = list(self._futures)
            try:
                self._runs.heartbeat(active)
            except Exception:
                log.exception("heartbeat failed")

    def resume(self, run_id: UUID) -> RunResumed:
        """Continue a run that crashed partway, from its last checkpoint."""
        kind, pending = self._check(run_id)
        if kind != "crash":
            raise ValidationFailed("the run is waiting for approval: approve or reject it instead")
        if self._on_resume is not None:
            try:
                self._on_resume(run_id)  # ADR 0006: the completed steps it will not repeat
            except Exception:
                log.exception("could not record the resume saving for run %s", run_id)
        self._submit(run_id, lambda: self._resume_now(run_id, None))
        return RunResumed(run_id=run_id, resumed_as="crash", next_steps=pending)

    def _check(self, run_id: UUID) -> tuple[str, list[str]]:
        if self._resume_check is None or self._resume is None:
            raise ValidationFailed("resume needs the workflow checkpointer, which is not configured")
        if self._runs.get(run_id) is None:
            raise NotFound(f"run {run_id} not found")
        with self._lock:
            if run_id in self._futures:
                raise ValidationFailed("the run is busy; try again when it stops")
        return self._resume_check(run_id)

    def _resume_now(self, run_id: UUID, decision: dict[str, Any] | None) -> None:
        assert self._resume is not None
        self._resume(run_id, decision)

    def _submit(self, run_id: UUID, work: Callable[[], None]) -> None:
        with self._lock:
            self._futures[run_id] = self._pool.submit(self._run_and_analyze, run_id, work)
        try:
            self._runs.heartbeat([run_id])
        except Exception:
            log.exception("heartbeat failed")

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
        self._stop.set()
        self._pool.shutdown(wait=wait)

    def _run_and_analyze(self, run_id: UUID, work: Callable[[], None]) -> None:
        try:
            work()  # the workflow never raises; it records errors as events
        finally:
            try:
                run = self._runs.get(run_id)
                if run is not None and not run.awaiting_approval:  # a paused run has no outcome yet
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
        savings: SavingsRepository | None = None,
        replay_saving_window_s: float = 600.0,
    ) -> None:
        self._runs = runs
        self._events = events
        self._pricing = pricing
        self._savings = savings
        self._replay_window = timedelta(seconds=replay_saving_window_s)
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
        card = summarize_root_cause(run.root_cause, events) if run.root_cause else None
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
            require_approval=run.require_approval,
            awaiting_approval=run.awaiting_approval,
            cancel_requested=run.cancel_requested,
            fault_labels=[fault_label(f.kind.value) or f.kind.value for f in run.faults],
            root_cause_confidence=run.root_cause.confidence if run.root_cause else None,
            root_cause_title=card.title if card else None,
            affected_steps=card.affected_steps if card else None,
        )

    def list_runs(
        self,
        limit: int = 50,
        project_id: str | None = None,
        *,
        q: str | None = None,
        status: RunStatus | None = None,
        offset: int = 0,
    ) -> list[RunSummary]:
        """Newest first. `q` matches the task (case-insensitive) or the start of the run id."""
        if not 1 <= limit <= 200:
            raise ValidationFailed("limit must be between 1 and 200")
        if not 0 <= offset <= 10_000:
            raise ValidationFailed("offset must be between 0 and 10000")
        if q is not None and len(q) > 200:
            raise ValidationFailed("q exceeds 200 characters")
        needle = (q or "").strip().lower()
        filtered = needle or status is not None
        runs = self._runs.list(project_id or self._default_project, MAX_SCAN if filtered else offset + limit)
        if status is not None:
            runs = [r for r in runs if r.status is status]
        if needle:
            runs = [r for r in runs if needle in r.task.lower() or str(r.run_id).startswith(needle)]
        page = runs[offset : offset + limit]
        return [self._summary(r, self._events.list(r.run_id)) for r in page]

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
        self.record_saving(run_id, "replay")
        if from_step is None and to_step is None:
            return timeline
        lo = max(from_step or 0, 0)
        hi = to_step if to_step is not None else len(timeline.steps) - 1
        if hi < lo:
            raise ValidationFailed("to_step must be >= from_step")
        return timeline.model_copy(update={"steps": [s for s in timeline.steps if lo <= s.index <= hi]})

    # ------------------------------------------------- ADR 0006: dashboard reads

    def record_saving(self, run_id: UUID, kind: str) -> Saving | None:
        """Record tokens not spent because recorded work was reused.

        replay: a recorded replay was served instead of re-running the run: the run's model tokens.
          Counted at most once per run per `replay_saving_window_s`, so a page that re-fetches the
          replay does not inflate it. Only for finished runs that used tokens.
        resume: a crashed run resumed from its checkpoint: the tokens of the model calls that
          already succeeded, which the resume does not repeat.
        Cost is the run's priced cost in the same proportion, or None when it is not priced.
        """
        if self._savings is None:
            return None
        run = self._run(run_id)
        events = self._events.list(run_id)
        a = self._run_analytics(run, events, self._pricing)
        total = (a.input_tokens or 0) + (a.output_tokens or 0) if a.input_tokens is not None else None
        now = datetime.now(UTC)
        if kind == "replay":
            if run.status is RunStatus.RUNNING or not total:
                return None
            last = self._savings.last(run_id, "replay")
            if last is not None and now - last.created_at < self._replay_window:
                return None
            tokens = total
        else:
            tokens = sum(
                (e.usage.total_tokens or 0)
                for e in events
                if e.event_type is EventType.LLM_CALL and e.status is EventStatus.SUCCEEDED and e.usage is not None
            )
            if not tokens:
                return None
        cost = None
        if a.estimated_cost_usd is not None and total:
            cost = round(a.estimated_cost_usd * tokens / total, 8)
        saving = Saving(
            id=uuid4(),
            project_id=run.project_id,
            run_id=run_id,
            kind="replay" if kind == "replay" else "resume",
            tokens=tokens,
            cost_usd=cost,
            created_at=now,
        )
        self._savings.record(saving)
        return saving

    def get_event_detail(self, event_id: UUID) -> EventDetail:
        event = self.get_event(event_id)
        run = self._run(event.run_id)
        detail = event_detail(event_id, self._events.list(run.run_id), self._events.dependencies(run.run_id),
                              run.root_cause)  # fmt: skip
        if detail is None:  # pragma: no cover - the event was just loaded
            raise NotFound(f"event {event_id} not found")
        return detail

    def get_impact(self, run_id: UUID) -> FailureImpact:
        run = self._run(run_id)
        return failure_impact(run_id, run.root_cause, self._events.list(run_id))

    def get_lineage(self, run_id: UUID) -> RunLineage:
        run = self._run(run_id)
        return run_lineage(run_id, self._events.list(run_id), run.root_cause)

    def export_run(self, run_id: UUID) -> dict[str, Any]:
        """Everything recorded about one run, in one JSON document (payloads are already redacted)."""
        run = self._run(run_id)
        events = self._events.list(run_id)
        deps = self._events.dependencies(run_id)
        return {
            "format": "memoryleak.run/v1",
            "exported_at": datetime.now(UTC).isoformat(),
            "run": self.get_run(run_id).model_dump(mode="json"),
            "explanation": self.explain_failure(run_id).model_dump(mode="json"),
            "impact": failure_impact(run_id, run.root_cause, events).model_dump(mode="json"),
            "analytics": self._run_analytics(run, events, self._pricing).model_dump(mode="json"),
            "graph": self._build_graph(events, deps, run.root_cause).model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in events],
            "dependencies": [d.model_dump(mode="json") for d in deps],
        }

    def overview(self, days: int = 7, project_id: str | None = None) -> Overview:
        project = project_id or self._default_project
        cutoff = datetime.now(UTC) - timedelta(days=days)
        runs = [r for r in self._runs.list(project, MAX_SCAN) if r.started_at >= cutoff]
        summaries = [self._summary(r, self._events.list(r.run_id)) for r in runs]
        return build_overview(summaries, self._savings, project, days)

    def get_analytics(self, run_id: UUID) -> RunAnalytics:
        run = self._run(run_id)
        return self._run_analytics(run, self._events.list(run_id), self._pricing)

    def explain_failure(self, run_id: UUID) -> Explanation:
        run = self._run(run_id)
        report = run.root_cause
        events = {e.event_id: e for e in self._events.list(run_id)}
        short = str(run_id)[:8]
        if run.status is RunStatus.RUNNING:
            waiting = run.awaiting_approval
            return Explanation(
                run_id=run_id,
                status=run.status,
                confidence=None,
                root_cause_event_id=None,
                root_cause=None,
                reason="The run is waiting for approval." if waiting else "The run is still in progress.",
                evidence=[],
                impact_path=[],
                affected_count=0,
                text=(
                    f"Run {short} passed its step gates and is waiting for a person to approve or reject it."
                    if waiting
                    else f"Run {short} is still running; ask again when it has finished."
                ),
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
        card = summarize_root_cause(report, list(events.values()))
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
            title=card.title if card else None,
            description=card.description if card else None,
            affected_steps=card.affected_steps if card else 0,
        )


class MemoryQueryService:
    """Read-only access to memory from outside the agents (search and history)."""

    def __init__(self, memory: MemoryService, validate_scope: Callable[[Scope], Scope]) -> None:
        self._memory = memory
        self._validate = validate_scope

    def search(
        self,
        scope: Scope,
        query: str,
        limit: int = 5,
        *,
        filter: dict[str, Any] | None = None,
        threshold: float | None = None,
        include_forgotten: bool = False,
    ) -> list[SearchResult]:
        return self._memory.search(
            self._validate(scope), query, limit, filter=filter, threshold=threshold, include_forgotten=include_forgotten
        )

    def history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]:
        versions = self._memory.get_history(self._validate(scope), fact_id)
        if not versions:
            raise NotFound(f"fact {fact_id} not found in scope {scope.project_id}:{scope.user_id or ''}")
        return versions

    def list_facts(self, scope: Scope, key_contains: str | None = None, limit: int = 100) -> list[FactSummary]:
        """The memory ledger page: active facts in a scope, newest change first."""
        return self._memory.list_facts(self._validate(scope), key_contains, limit)

    def run_activity(self, run_id: UUID) -> list[MemoryActivity]:
        """The run page's Memory tab: every save and search the run made."""
        return self._memory.run_activity(run_id)
