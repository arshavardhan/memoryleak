from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from causal_analysis import analyze_run
from ml_fixtures import load, names
from shared.models import Dependency, Event, EventStatus, EventType, Run, RunStatus

E = EventType


@pytest.mark.parametrize("name", names())
def test_matches_committed_expectation(name: str) -> None:
    f = load(name)
    assert analyze_run(f.run, f.events, f.deps).model_dump(mode="json") == f.expected["root_cause"]


def _root(name: str) -> tuple[Event, list[Event], list[str], str]:
    f = load(name)
    report = analyze_run(f.run, f.events, f.deps)
    ids = f.by_id()
    assert report.root_cause_event_id is not None
    return ids[report.root_cause_event_id], [ids[i] for i in report.impact_path], report.evidence, report.confidence


def test_healthy_run_has_no_cause() -> None:
    f = load("healthy")
    report = analyze_run(f.run, f.events, f.deps)
    assert (report.confidence, report.root_cause_event_id, report.impact_path, report.evidence) == (
        "none",
        None,
        [],
        [],
    )


def test_memory_poison_names_the_poisoned_save_with_full_impact_path() -> None:
    root, path, evidence, confidence = _root("memory_poison")
    assert (root.event_type, confidence) == (E.MEMORY_SAVE, "confirmed")
    assert root.input_payload is not None and root.input_payload["fact_key"] == "scooter:volta-x1:range_km"
    assert [(e.event_type, e.agent_name) for e in path] == [
        (E.MEMORY_SAVE, "research"),
        (E.MEMORY_SEARCH, "analysis"),
        (E.AGENT_COMPLETED, "analysis"),
        (E.AGENT_STARTED, "validator"),
        (E.VALIDATION_RESULT, "validator"),
    ]
    assert evidence[0] == "memory_save scooter:volta-x1:range_km v1 was injected (original 115, injected 40)"
    assert "validation_result failed: scooter:volta-x1:range_km expected 115, got 40" in evidence


def test_memory_poison_affected_events_follow_consumed_edges() -> None:
    f = load("memory_poison")
    report = analyze_run(f.run, f.events, f.deps)
    ids = f.by_id()
    affected = [ids[i] for i in report.affected_event_ids]
    assert report.root_cause_event_id not in report.affected_event_ids
    assert set(report.impact_path[1:]) <= set(report.affected_event_ids)
    assert {e.event_type for e in affected} == {
        E.MEMORY_SEARCH,
        E.AGENT_COMPLETED,
        E.AGENT_STARTED,
        E.VALIDATION_RESULT,
    }
    assert all(e.agent_name != "planner" for e in affected)


def test_injected_fault_events_are_evidence_never_candidates() -> None:
    for name in ("memory_poison", "tool_error", "corrupt_state", "wrong_output", "validation_failure"):
        root, _, evidence, _ = _root(name)
        assert root.event_type is not E.INJECTED_FAULT
        assert any(line.startswith("injected_fault ") for line in evidence)


@pytest.mark.parametrize(
    ("name", "root_type", "agent"),
    [
        ("tool_error", E.TOOL_CALL, "research"),
        ("corrupt_state", E.STATE_UPDATE, "research"),
        ("wrong_output", E.STATE_UPDATE, "analysis"),
        ("validation_failure", E.VALIDATION_RESULT, "validator"),
    ],
)
def test_each_fault_kind_is_found_and_confirmed(name: str, root_type: EventType, agent: str) -> None:
    root, path, _, confidence = _root(name)
    assert (root.event_type, root.agent_name, confidence) == (root_type, agent, "confirmed")
    assert root.is_injected
    assert path[0] == root


def test_missing_link_is_derived_from_recorded_results_and_labelled() -> None:
    root, path, evidence, confidence = _root("missing_link")
    assert (root.event_type, confidence) == (E.MEMORY_SAVE, "confirmed")
    # the search did not record the link; its recorded results still name the poisoned version
    assert [e.event_type for e in path] == [
        E.MEMORY_SAVE,
        E.MEMORY_SEARCH,
        E.AGENT_COMPLETED,
        E.AGENT_STARTED,
        E.VALIDATION_RESULT,
    ]
    assert any("was not recorded by the search; it is derived" in line for line in evidence)


def test_no_derived_links_when_everything_was_recorded() -> None:
    _, _, evidence, _ = _root("memory_poison")
    assert not any("derived" in line for line in evidence)


def test_unmarked_wrong_fact_falls_back_to_suspected_save() -> None:
    root, path, evidence, confidence = _root("unmarked_wrong_fact")
    assert (root.event_type, confidence) == (E.MEMORY_SAVE, "suspected")
    assert not root.is_injected and root.input_payload is not None
    assert root.input_payload["content"] == "Volta X1 range_km: 40"
    assert any(line.startswith("no upstream step was marked faulty") for line in evidence)
    assert path[-1].event_type is E.VALIDATION_RESULT


# ------------------------------------------------------- synthetic unit cases

RUN_ID, TRACE = uuid4(), uuid4()
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def ev(seq: int, t: EventType, status: EventStatus = EventStatus.SUCCEEDED, **kw: object) -> Event:
    return Event(
        event_id=uuid4(),
        run_id=RUN_ID,
        project_id="p",
        trace_id=TRACE,
        sequence=seq,
        event_type=t,
        status=status,
        started_at=T0,
        **kw,
    )  # type: ignore[arg-type]


def dep(child: Event, parent: Event, kind: str = "parent") -> Dependency:
    return Dependency(event_id=child.event_id, depends_on_event_id=parent.event_id, kind=kind)  # type: ignore[arg-type]


def run() -> Run:
    return Run(run_id=RUN_ID, project_id="p", task="t", status=RunStatus.FAILED, is_sandbox=False, started_at=T0)


def test_manual_flag_only_is_suspected() -> None:
    start = ev(1, E.AGENT_STARTED, EventStatus.STARTED, agent_name="a")
    tool = ev(2, E.TOOL_CALL, EventStatus.FLAGGED, flags=["manual"], agent_name="a")
    done = ev(3, E.AGENT_COMPLETED, agent_name="a")
    val = ev(4, E.VALIDATION_RESULT, EventStatus.FAILED, flags=["validation_failed"])
    deps = [dep(tool, start), dep(done, start), dep(val, done, "consumed")]
    report = analyze_run(run(), [start, tool, done, val], deps)
    assert (report.root_cause_event_id, report.confidence) == (tool.event_id, "suspected")
    assert report.impact_path == [tool.event_id, done.event_id, val.event_id]


def test_unlinked_faulty_event_is_never_blamed() -> None:
    bad = ev(1, E.TOOL_CALL, EventStatus.FAILED, flags=["tool_exception"])
    val = ev(2, E.VALIDATION_RESULT, EventStatus.FAILED)
    report = analyze_run(run(), [bad, val], [])
    assert report.root_cause_event_id == val.event_id
    assert report.impact_path == [val.event_id]
    assert "no recorded link" in report.reason


def test_dependency_to_unknown_event_is_ignored() -> None:
    val = ev(1, E.VALIDATION_RESULT, EventStatus.FAILED)
    ghost = Dependency(event_id=val.event_id, depends_on_event_id=UUID(int=7), kind="consumed")
    report = analyze_run(run(), [val], [ghost])
    assert report.root_cause_event_id == val.event_id and report.affected_event_ids == []


def test_last_failed_event_is_terminal_without_validation() -> None:
    a = ev(1, E.LLM_CALL, EventStatus.FAILED, flags=["schema_invalid"])
    b = ev(2, E.ERROR, EventStatus.FAILED)
    report = analyze_run(run(), [a, b], [dep(b, a, "consumed")])
    assert (report.root_cause_event_id, report.confidence) == (a.event_id, "confirmed")
