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

    def create(self, project_id: str, task: str, faults: list[Any], is_sandbox: bool) -> UUID:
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

    def __init__(self, memory: Any | None = None, chat: Any | None = None) -> None:
        from agent_runtime.fakes import demo_chat_model
        from memory import DefaultMemoryService, FakeEmbeddingProvider, InMemoryMemoryRepository

        self.recorder = observability.InMemoryRecorder()
        self.runs = FakeRunRepository()
        self.memory = memory or DefaultMemoryService(
            InMemoryMemoryRepository(), FakeEmbeddingProvider(16), self.recorder
        )
        self.chat = chat or demo_chat_model()

    def run(
        self, faults: list[Any] | None = None, *, task: str | None = None, sandbox: bool | None = None
    ) -> RunResult:
        from agent_runtime import RuntimeDeps, load_dataset, run_workflow

        faults = list(faults or [])
        run_id = self.runs.create(
            "demo", task or load_dataset().default_task, faults, bool(faults) if sandbox is None else sandbox
        )
        previous = observability.get_recorder()
        observability.set_recorder(self.recorder)
        try:
            run_workflow(run_id, RuntimeDeps(self.runs, self.chat, self.memory))
        finally:
            observability.set_recorder(previous)
        return RunResult(self.runs.get(run_id), self.recorder.events(run_id), self.recorder.dependencies(run_id))


def new_id() -> UUID:
    return uuid4()


def sqlite_engine(path: str, dimensions: int) -> Any:
    """A SQLAlchemy engine like the backend's event_store one: WAL, busy_timeout, FKs,
    sqlite-vec loaded on every connection, memory tables created from `memory_ddl`."""
    import sqlite_vec
    from sqlalchemy import create_engine, event, text

    from memory.storage.schema import memory_ddl

    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn: Any, _: Any) -> None:
        dbapi_conn.enable_load_extension(True)
        sqlite_vec.load(dbapi_conn)
        dbapi_conn.enable_load_extension(False)
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    with engine.begin() as c:
        for stmt in memory_ddl(dimensions):
            c.execute(text(stmt))
    return engine
