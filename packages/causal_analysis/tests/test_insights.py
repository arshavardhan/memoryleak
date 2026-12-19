"""Dashboard read models (ADR 0006) over the recorded fixture runs."""

from __future__ import annotations

import pytest

from causal_analysis import build_graph, event_detail, failure_impact, run_lineage, summarize_root_cause
from ml_fixtures import load
from shared.models import EventType


@pytest.mark.parametrize(
    ("name", "title", "steps"),
    [
        ("memory_poison", "Poisoned memory fact", 3),
        ("prompt_injection", "Prompt injection in memory", 2),
        ("wrong_output", "Wrong agent output", 1),
        ("corrupt_state", "Corrupted agent state", 1),
        ("tool_error", "Tool call failure", 0),
        ("validation_failure", "Forced validation failure", 0),
    ],
)
def test_root_cause_card(name: str, title: str, steps: int) -> None:
    f = load(name)
    card = summarize_root_cause(f.run.root_cause, f.events)
    assert card is not None and card.title == title and card.affected_steps == steps
    assert card.confidence == "confirmed" and card.description.endswith(".")


def test_poison_card_reads_like_the_dashboard() -> None:
    f = load("memory_poison")
    card = summarize_root_cause(f.run.root_cause, f.events)
    assert card is not None and card.fault_kind == "memory_poison" and card.root_agent == "research"
    assert card.description == (
        "An incorrect memory value was injected during Research and later reached Analysis, Validator, "
        "ending in a failed validator check."
    )


def test_healthy_run_has_no_card_or_stages() -> None:
    f = load("healthy")
    assert summarize_root_cause(f.run.root_cause, f.events) is None
    assert failure_impact(f.run.run_id, f.run.root_cause, f.events).stages == []


def test_failure_impact_stages_for_poison() -> None:
    f = load("memory_poison")
    impact = failure_impact(f.run.run_id, f.run.root_cause, f.events)
    assert [s.stage for s in impact.stages] == ["root_cause", "direct_impact", "downstream_impact"]
    root, direct, downstream = impact.stages
    assert root.title == "Research: Poisoned memory fact"
    assert root.detail == "injected scooter:volta-x1:range_km = 40 (was 115)"
    assert direct.detail == "Analysis retrieved 40 for 'volta x1'"
    assert downstream.detail.startswith("validator flagged scooter:volta-x1:range_km: expected 115, got 40")
    assert impact.affected_event_ids == f.run.root_cause.affected_event_ids  # type: ignore[union-attr]


def test_event_inspector_for_the_poisoned_save() -> None:
    f = load("memory_poison")
    rc = f.run.root_cause
    assert rc is not None and rc.root_cause_event_id is not None
    d = event_detail(rc.root_cause_event_id, f.events, f.deps, rc)
    assert d is not None and d.is_root_cause and d.on_impact_path
    assert d.step_count == len(f.events) and 1 <= d.step_index <= d.step_count
    assert d.duration_ms is not None and d.duration_ms >= 0
    assert d.memory is not None and d.memory.fact_key == "scooter:volta-x1:range_km"
    assert (d.memory.original_value, d.memory.value) == ("Volta X1 range_km: 115", "Volta X1 range_km: 40")
    assert d.memory.fact_id is not None and d.memory.version == 1
    assert d.parent is not None and d.parent.event_type is EventType.AGENT_STARTED
    assert d.consumed_by and all(c.event_type is EventType.MEMORY_SEARCH for c in d.consumed_by)
    search = d.consumed_by[0]
    s = event_detail(search.event_id, f.events, f.deps, rc)
    assert s is not None and s.memory is not None and s.memory.results


def test_lineage_follows_a_fact_from_save_to_claim() -> None:
    f = load("memory_poison")
    lineage = run_lineage(f.run.run_id, f.events, f.run.root_cause)
    assert len(lineage.facts) == 20
    fact = next(x for x in lineage.facts if x.fact_key == "scooter:volta-x1:range_km")
    assert [(v.value, v.injected, v.agent) for v in fact.versions] == [("40", True, "research")]
    assert fact.retrieved_by and all(u.agent == "analysis" for u in fact.retrieved_by)
    assert [c.label for c in fact.consumed_by] == ["analysis"]
    assert fact.claimed_value == "40" and fact.on_impact_path and not fact.blocked_by_guardrail


def test_lineage_marks_guardrail_blocks() -> None:
    f = load("prompt_injection")
    fact = next(x for x in run_lineage(f.run.run_id, f.events, f.run.root_cause).facts
                if x.fact_key == "scooter:volta-x1:range_km")  # fmt: skip
    assert fact.blocked_by_guardrail and fact.claimed_value is None


def test_consumed_edges_are_labelled() -> None:
    f = load("memory_poison")
    g = build_graph(f.events, f.deps, f.run.root_cause)
    labels = {e.label for e in g.edges if e.kind == "consumed"}
    assert "consumed memory (poisoned)" in labels and "consumed memory" in labels
    assert all(e.label is None for e in g.edges if e.kind == "parent")
