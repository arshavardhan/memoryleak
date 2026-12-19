"""Test helpers shared by the AI-agent packages' tests (never imported by package code)."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import observability
from shared.models import Event, EventType, RunStatus


@dataclass
class TracedRun:
    run_id: UUID
    recorder: observability.InMemoryRecorder
    ctx: observability.TraceContext

    def events(self, event_type: EventType | None = None) -> list[Event]:
        return [e for e in self.recorder.events(self.run_id) if event_type is None or e.event_type is event_type]

    def types(self) -> list[str]:
        return [e.event_type.value for e in self.recorder.events(self.run_id)]


@contextmanager
def traced_run(project_id: str = "demo", initial: dict[str, Any] | None = None) -> Iterator[TracedRun]:
    recorder = observability.InMemoryRecorder()
    run_id = uuid4()
    ctx = observability.start_run(run_id, project_id, input=initial or {}, recorder=recorder)
    try:
        yield TracedRun(run_id, recorder, ctx)
    finally:
        if observability.current_context() is ctx:
            observability.finish_run(ctx, RunStatus.SUCCEEDED)


def in_agent(agent: str, fn: Callable[[], dict[str, Any]], state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Run `fn` inside a traced node for `agent` and return its (provenance-extended) update."""

    def node(_: Mapping[str, Any]) -> dict[str, Any]:
        return fn()

    return observability.traced_node(agent)(node)(dict(state or {}))


class FakeRunRepository:
    """RunRepository port in memory (the backend's real one lives in event_store)."""

    def __init__(self) -> None:
        from shared.models import Run

        self.runs: dict[UUID, Run] = {}

    def create(
        self, project_id: str, task: str, faults: list[Any], is_sandbox: bool, *, require_approval: bool = False
    ) -> UUID:
        from datetime import UTC, datetime

        from shared.models import Run

        run_id = uuid4()
        self.runs[run_id] = Run(
            run_id=run_id,
            project_id=project_id,
            task=task,
            status=RunStatus.RUNNING,
            is_sandbox=is_sandbox,
            faults=faults,
            started_at=datetime.now(UTC),
            require_approval=require_approval,
        )
        return run_id

    def get(self, run_id: UUID) -> Any:
        return self.runs.get(run_id)

    def list(self, project_id: str, limit: int = 50) -> list[Any]:
        return [r for r in self.runs.values() if r.project_id == project_id][:limit]

    def finish(self, run_id: UUID, status: RunStatus) -> None:
        from datetime import UTC, datetime

        self.runs[run_id] = self.runs[run_id].model_copy(update={"status": status, "ended_at": datetime.now(UTC)})

    def set_root_cause(self, run_id: UUID, report: Any) -> None:
        self.runs[run_id] = self.runs[run_id].model_copy(update={"root_cause": report})

    def set_awaiting_approval(self, run_id: UUID, awaiting: bool) -> None:
        self.runs[run_id] = self.runs[run_id].model_copy(update={"awaiting_approval": awaiting})

    def request_cancel(self, run_id: UUID) -> None:
        self.runs[run_id] = self.runs[run_id].model_copy(update={"cancel_requested": True})

    def heartbeat(self, run_ids: list[UUID]) -> None:
        from datetime import UTC, datetime

        for r in run_ids:
            if r in self.runs and self.runs[r].status is RunStatus.RUNNING:
                self.runs[r] = self.runs[r].model_copy(update={"heartbeat_at": datetime.now(UTC)})

    def stale_running(self, older_than: Any) -> list[Any]:
        return [
            r
            for r in self.runs.values()
            if r.status is RunStatus.RUNNING
            and not r.awaiting_approval
            and (r.heartbeat_at or r.started_at) < older_than
        ]

    def reopen(self, run_id: UUID) -> None:
        self.runs[run_id] = self.runs[run_id].model_copy(
            update={"status": RunStatus.RUNNING, "ended_at": None, "root_cause": None}
        )


@dataclass
class RunResult:
    run: Any  # shared.models.Run
    events: list[Event]
    dependencies: list[Any]  # list[Dependency]

    def of(self, event_type: EventType, agent: str | None = None) -> list[Event]:
        return [e for e in self.events if e.event_type is event_type and (agent is None or e.agent_name == agent)]

    def one(self, event_type: EventType, agent: str | None = None) -> Event:
        (event,) = self.of(event_type, agent)
        return event

    def by_id(self) -> dict[UUID, Event]:
        return {e.event_id: e for e in self.events}


class WorkflowHarness:
    """Runs the real workflow with fake model/embedder against a given memory service."""

    def __init__(
        self,
        memory: Any | None = None,
        chat: Any | None = None,
        *,
        max_concurrency: int | None = None,
        checkpointer: Any = None,
        max_attempts: int = 2,
    ) -> None:
        from agent_runtime.fakes import demo_chat_model
        from memory import DefaultMemoryService, FakeEmbeddingProvider, InMemoryMemoryRepository

        self.recorder = observability.InMemoryRecorder()
        self.runs = FakeRunRepository()
        self.memory = memory or DefaultMemoryService(
            InMemoryMemoryRepository(), FakeEmbeddingProvider(16), self.recorder
        )
        self.chat = chat or demo_chat_model()
        self.max_concurrency = max_concurrency
        self.checkpointer = checkpointer
        self.max_attempts = max_attempts
        self.limits: Any = None
        self.preflight: Any = None
        self.guardrails = True

    def deps(self) -> Any:
        from agent_runtime import RuntimeDeps

        return RuntimeDeps(
            self.runs,
            self.chat,
            self.memory,
            checkpointer=self.checkpointer,
            max_attempts=self.max_attempts,
            max_concurrency=self.max_concurrency,
            limits=self.limits,
            preflight=self.preflight,
            guardrails=self.guardrails,
        )

    def result(self, run_id: UUID) -> RunResult:
        return RunResult(self.runs.get(run_id), self.recorder.events(run_id), self.recorder.dependencies(run_id))

    def recording(self) -> Any:
        """Context manager: route the global recorder to this harness while it is open."""
        harness = self

        @contextmanager
        def scope() -> Iterator[None]:
            previous = observability.get_recorder()
            observability.set_recorder(harness.recorder)
            try:
                yield
            finally:
                observability.set_recorder(previous)

        return scope()

    def run(
        self,
        faults: list[Any] | None = None,
        *,
        task: str | None = None,
        sandbox: bool | None = None,
        require_approval: bool = False,
    ) -> RunResult:
        from agent_runtime import load_dataset, run_workflow

        faults = list(faults or [])
        run_id = self.runs.create(
            "demo",
            task or load_dataset().default_task,
            faults,
            bool(faults) if sandbox is None else sandbox,
            require_approval=require_approval,
        )
        with self.recording():
            run_workflow(run_id, self.deps())
        return self.result(run_id)

    def resume(self, run_id: UUID, decision: dict[str, Any] | None = None) -> RunResult:
        from agent_runtime import resume_check, resume_workflow

        resume_check(run_id, self.deps())
        with self.recording():
            resume_workflow(run_id, self.deps(), decision=decision)
        return self.result(run_id)


def new_id() -> UUID:
    return uuid4()


def sqlite_engine(path: str, dimensions: int) -> Any:
    """The production engine factory on a temp file, migrated to head (all tables)."""
    from event_store import build_engine, migrate

    engine = build_engine(path)
    migrate(engine, dimensions)
    return engine


def fake_container(home: Any, *, dims: int = 16, **settings: Any) -> Any:
    """A real container (SQLite, migrations, services) with the fake chat model and embedder."""
    from agent_runtime.fakes import demo_chat_model
    from app_core import build_container
    from memory import FakeEmbeddingProvider
    from shared.settings import Settings

    cfg = Settings(MEMORY_LEAK_HOME=home, EMBEDDING_DIMENSIONS=dims, _env_file=None, **settings)  # type: ignore[call-arg]
    return build_container(cfg, chat=demo_chat_model(), embedder=FakeEmbeddingProvider(dims))


POISON = {"kind": "memory_poison", "target_agent": "research"}
