from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from app_core import Container, create_token, doctor, initialize, read_token, reset_demo, token_matches
from ml_testing import POISON, fake_container
from shared.errors import NotFound, ValidationFailed
from shared.models import EventType, FaultSpec, RunStatus, Scope

FAULT = FaultSpec.model_validate(POISON)


def finished(c: Container, faults: list[FaultSpec] | None = None, task: str | None = None) -> Any:
    run_id = c.run_service.start(task, faults)
    c.run_service.wait(run_id, 30)
    return run_id


def test_start_runs_in_background_and_stores_root_cause(container: Container) -> None:
    healthy = finished(container)
    poisoned = finished(container, [FAULT])
    h, p = container.query_service.get_run(healthy), container.query_service.get_run(poisoned)
    assert (h.status, h.is_sandbox, p.status, p.is_sandbox) == (RunStatus.SUCCEEDED, False, RunStatus.FAILED, True)
    assert h.root_cause is not None and h.root_cause.confidence == "none" and h.root_cause_event_id is None
    assert p.root_cause is not None and p.root_cause.confidence == "confirmed"
    root = container.query_service.get_event(p.root_cause.root_cause_event_id)  # type: ignore[arg-type]
    assert root.event_type is EventType.MEMORY_SAVE and root.is_injected
    assert h.event_count == 70 and h.total_tokens == 1000 and h.estimated_cost_usd is None and h.duration_ms


def test_start_validates_input(container: Container) -> None:
    with pytest.raises(ValidationFailed):
        container.run_service.start("x" * 2001)
    with pytest.raises(ValidationFailed):
        container.run_service.start(None, [FAULT] * 6)


def test_inject_failure_creates_new_sandbox_run_and_leaves_history(container: Container) -> None:
    original = finished(container)
    before = container.query_service.list_events(original)
    new = container.run_service.inject_failure(original, [FAULT])
    container.run_service.wait(new, 30)
    assert new != original
    run = container.runs.get(new)
    assert run is not None and run.is_sandbox and run.task == container.runs.get(original).task  # type: ignore[union-attr]
    assert container.query_service.list_events(original) == before
    assert container.query_service.get_run(original).status is RunStatus.SUCCEEDED
    with pytest.raises(ValidationFailed):
        container.run_service.inject_failure(original, [])
    with pytest.raises(NotFound):
        container.run_service.inject_failure(uuid4(), [FAULT])


def test_explain_failure(container: Container) -> None:
    run_id = finished(container, [FAULT])
    e = container.query_service.explain_failure(run_id)
    assert e.confidence == "confirmed" and e.root_cause == "memory_save scooter:volta-x1:range_km v1"
    assert e.impact_path[0].startswith("memory_save") and e.impact_path[-1].startswith("validation_result")
    assert "original 115, injected 40" in e.text and "expected 115, got 40" in e.text
    healthy = container.query_service.explain_failure(finished(container))
    assert healthy.confidence == "none" and "No failure" in healthy.text


def test_every_query(container: Container) -> None:
    run_id = finished(container, [FAULT])
    q = container.query_service
    assert [r.run_id for r in q.list_runs(limit=10)] == [run_id]
    events = q.list_events(run_id)
    assert q.list_events(run_id, after_sequence=40) == events[40:]
    assert q.get_event(events[0].event_id) == events[0]
    graph = q.get_graph(run_id)
    assert any(n.is_root_cause for n in graph.nodes)
    replay = q.get_replay(run_id)
    assert replay.mode == "recorded" and len(replay.steps) == len(events)
    window = q.get_replay(run_id, 5, 9)
    assert [s.index for s in window.steps] == [5, 6, 7, 8, 9]
    analytics = q.get_analytics(run_id)
    assert [a.agent_name for a in analytics.per_agent] == [
        "planner",
        "plan_gate",
        "research",
        "research_gate",
        "analysis",
        "analysis_gate",
        "validator",
    ]
    assert q.latest_run_id(failed_only=True) == run_id
    for bad in (lambda: q.get_run(uuid4()), lambda: q.get_event(uuid4()), lambda: q.get_graph(uuid4())):
        with pytest.raises(NotFound):
            bad()
    with pytest.raises(ValidationFailed):
        q.list_runs(limit=0)
    with pytest.raises(ValidationFailed):
        q.get_replay(run_id, 9, 5)


def test_manual_flag_reanalyses_finished_run(container: Container) -> None:
    run_id = finished(container)
    tool = next(e for e in container.query_service.list_events(run_id) if e.event_type is EventType.TOOL_CALL)
    updated = container.run_service.flag_event(tool.event_id, "results look stale")
    assert "manual" in updated.flags
    rc = container.query_service.get_run(run_id).root_cause
    assert rc is not None and rc.confidence == "none"  # a manual flag alone is not a failure
    with pytest.raises(ValidationFailed):
        container.run_service.flag_event(tool.event_id, "  ")


def test_memory_query_is_scoped_and_read_only_for_facts(container: Container) -> None:
    run_id = finished(container, [FAULT])
    m = container.memory_query_service
    sandbox = Scope(project_id="demo", user_id=f"sandbox-{run_id}")
    hits = m.search(sandbox, "Volta X1 range_km", limit=5)
    hit = next(h for h in hits if h.fact.fact_key == "scooter:volta-x1:range_km")
    assert hit.fact.content.endswith(": 40")
    assert m.search(Scope(project_id="demo", user_id="baseline"), "Volta X1", limit=5) == []
    assert m.history(sandbox, hit.fact.fact_id)[0].version_id == hit.fact.version_id
    with pytest.raises(NotFound):
        m.history(Scope(project_id="demo", user_id="baseline"), hit.fact.fact_id)
    with pytest.raises(ValidationFailed):
        m.search(Scope(project_id="bad scope"), "x")


def test_health(container: Container) -> None:
    h = container.health()
    assert h.status == "ok" and h.database.startswith("ok") and h.memory_backend == "sqlite"
    assert h.memory_fallback is False and h.llm_configured is False


def test_initialize_token_and_doctor(tmp_path: Path) -> None:
    from shared.settings import Settings

    s = Settings(MEMORY_LEAK_HOME=tmp_path / "h", EMBEDDING_DIMENSIONS=16, _env_file=None)  # type: ignore[call-arg]
    report = initialize(s)
    assert report.token_created and report.schema_revision == "0004" and report.pricing_seeded == 0
    token = read_token(s)
    assert token and len(token) >= 43
    if os.name != "nt":  # Windows has no Unix permission bits
        assert (s.token_path.stat().st_mode & 0o777) == 0o600
    assert initialize(s).token_created is False and read_token(s) == token
    rotated, created = create_token(s, rotate=True)
    assert created and rotated != token and token_matches(rotated, rotated) and not token_matches(rotated, token)
    checks = {c.name: c for c in doctor(s)}
    assert checks["database"].ok and checks["token"].ok and checks["sqlite-vec"].ok and checks["fts5"].ok
    assert not checks["llm"].ok and checks["llm"].fix


def test_reset_demo_keeps_baseline(tmp_path: Path) -> None:
    c = fake_container(tmp_path / "h")
    try:
        finished(c)
        finished(c, [FAULT])
        counts = reset_demo(c.settings)
        assert counts["runs"] == 2 and counts["memory_facts"] == 20
        assert c.query_service.list_runs() == []
        base = c.memory.search(Scope(project_id="demo", user_id="baseline"), "Volta X1 range_km", limit=5)
        assert any(h.fact.content == "Volta X1 range_km: 115" for h in base)
    finally:
        c.close()
