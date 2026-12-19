"""Event linking rules (contract section 7) on a real two-node LangGraph graph, recorded to SQLite."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypedDict
from uuid import UUID

import pytest
from langgraph.graph import END, START, StateGraph

import observability as obs
from event_store import SqlEventRepository, SqlRunRepository, build_engine, migrate
from shared.models import Event, EventStatus, EventType, RunStatus, Usage

E = EventType


class State(TypedDict, total=False):
    task: str
    notes: list[str]
    answer: str
    _provenance: dict[str, str]


@obs.traced_tool("lookup")
def lookup(q: str) -> list[str]:
    if q == "boom":
        raise RuntimeError("tool down")
    return [f"note about {q}"]


@obs.traced_node("first")
def first(state: Mapping[str, Any]) -> dict[str, Any]:
    with obs.span(E.LLM_CALL, model_name="fake", input={"api_key": "sk-secret", "q": state["task"]}) as sp:
        sp.set_usage(None)  # provider returned no usage
        sp.set_output({"ok": True})
    return {"notes": lookup(state["task"])}


@obs.traced_node("second")
def second(state: Mapping[str, Any]) -> dict[str, Any]:
    with obs.span(E.MEMORY_SEARCH, input={"q": "x"}) as sp:
        sp.set_output({"n": 0})
    obs.note_consumed([sp.event_id])
    return {"answer": " ".join(state["notes"])}


def graph() -> Any:
    g = StateGraph(State)
    g.add_node("first", first)
    g.add_node("second", second)
    g.add_edge(START, "first")
    g.add_edge("first", "second")
    g.add_edge("second", END)
    return g.compile()


@pytest.fixture
def stores(tmp_path: Path) -> tuple[SqlRunRepository, SqlEventRepository]:
    engine = build_engine(tmp_path / "ml.db")
    migrate(engine, 16)
    return SqlRunRepository(engine), SqlEventRepository(engine)


def run_graph(stores: tuple[SqlRunRepository, SqlEventRepository], task: str) -> tuple[UUID, list[Event], Any]:
    runs, events = stores
    run_id = runs.create("demo", task, [], False)
    ctx = obs.start_run(run_id, "demo", input={"task": task}, recorder=obs.RepositoryRecorder(events))
    result: Any = None
    try:
        result = graph().invoke({"task": task}, config=obs.trace_config(ctx))
        obs.finish_run(ctx, RunStatus.SUCCEEDED)
    except Exception as exc:
        obs.record_error(ctx, exc)
        obs.finish_run(ctx, RunStatus.FAILED)
    return run_id, events.list(run_id), result


def test_exact_sequence_links_and_provenance(stores: tuple[SqlRunRepository, SqlEventRepository]) -> None:
    run_id, evs, result = run_graph(stores, "scooters")
    assert [(e.event_type.value, e.agent_name) for e in evs] == [
        ("run_started", None),
        ("agent_started", "first"),
        ("llm_call", "first"),
        ("tool_call", "first"),
        ("state_update", "first"),
        ("agent_completed", "first"),
        ("agent_started", "second"),
        ("memory_search", "second"),
        ("state_update", "second"),
        ("agent_completed", "second"),
        ("run_completed", None),
    ]
    assert [e.sequence for e in evs] == list(range(1, 12))
    assert all(e.run_id == run_id for e in evs)
    run_started, a1, llm, tool, su1, c1, a2, search, su2, c2, done = evs
    # structure
    assert a1.parent_event_id == a2.parent_event_id == run_started.event_id
    assert {llm.parent_event_id, tool.parent_event_id, su1.parent_event_id, c1.parent_event_id} == {a1.event_id}
    assert {search.parent_event_id, su2.parent_event_id, c2.parent_event_id} == {a2.event_id}
    # data flow: provenance and note_consumed
    assert a1.caused_by_event_ids == []
    assert a2.caused_by_event_ids == [c1.event_id]
    assert c2.caused_by_event_ids == [search.event_id]
    # each node returns only its own fields' producers; LangGraph merges them (merge_provenance)
    assert result["_provenance"] == {"answer": str(c2.event_id)}
    assert su1.output_payload == {"notes": ["note about scooters"]}
    # honest usage and redaction
    assert llm.usage is None and llm.input_payload == {"api_key": "[REDACTED]", "q": "scooters"}
    assert done.status is EventStatus.SUCCEEDED
    kinds = {(d.event_id, d.depends_on_event_id, d.kind) for d in stores[1].dependencies(run_id)}
    assert (a2.event_id, c1.event_id, "consumed") in kinds and (c2.event_id, search.event_id, "consumed") in kinds


def test_failed_tool_span_and_failed_agent(stores: tuple[SqlRunRepository, SqlEventRepository]) -> None:
    _, evs, _ = run_graph(stores, "boom")
    by_type = {e.event_type: e for e in evs}
    tool = by_type[E.TOOL_CALL]
    assert tool.status is EventStatus.FAILED and "tool_exception" in tool.flags and tool.error_type == "RuntimeError"
    completed = [e for e in evs if e.event_type is E.AGENT_COMPLETED]
    assert len(completed) == 1 and completed[0].status is EventStatus.FAILED
    error = by_type[E.ERROR]
    assert error.caused_by_event_ids == [completed[0].event_id]
    assert by_type[E.RUN_COMPLETED].status is EventStatus.FAILED
    assert not [e for e in evs if e.agent_name == "second"]


def test_context_restored_from_config_in_another_thread(stores: tuple[SqlRunRepository, SqlEventRepository]) -> None:
    runs, events = stores
    run_id = runs.create("demo", "t", [], False)
    ctx = obs.start_run(run_id, "demo", recorder=obs.RepositoryRecorder(events))
    out: dict[str, Any] = {}

    def worker() -> None:  # a fresh thread: the ContextVar is empty here
        assert obs.current_context() is None
        out.update(first({"task": "thread"}, obs.trace_config(ctx)))

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    obs.finish_run(ctx, RunStatus.SUCCEEDED)
    evs = events.list(run_id)
    started = next(e for e in evs if e.event_type is E.AGENT_STARTED)
    assert {e.parent_event_id for e in evs if e.agent_name == "first" and e.event_type is not E.AGENT_STARTED} == {
        started.event_id
    }
    assert all(e.run_id == run_id for e in evs) and "notes" in out


def test_span_without_context_records_nothing() -> None:
    with obs.span(E.TOOL_CALL) as sp:
        sp.set_usage(Usage())
    assert sp.event_id is None and not sp.active


def test_noop_recorder() -> None:
    e = Event.model_validate(
        {
            "event_id": UUID(int=1),
            "run_id": UUID(int=2),
            "project_id": "p",
            "trace_id": UUID(int=3),
            "event_type": "error",
            "status": "failed",
            "started_at": "2026-01-01T00:00:00Z",
        }
    )
    assert obs.NoOpRecorder().record(e) is e
