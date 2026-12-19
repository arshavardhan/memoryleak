from __future__ import annotations

import pytest

from causal_analysis import analyze_run, build_graph
from ml_fixtures import load, names
from shared.models import EventType, RunGraph


def graph(name: str) -> RunGraph:
    f = load(name)
    return build_graph(f.events, f.deps, analyze_run(f.run, f.events, f.deps))


@pytest.mark.parametrize("name", names())
def test_matches_committed_expectation(name: str) -> None:
    assert graph(name).model_dump(mode="json") == load(name).expected["graph"]


NODES = ["planner", "plan_gate", "research", "research_worker volta-x1", "research_worker zippa-city",
         "research_worker kaveri-e2", "research_worker ampro-lite", "research_join", "research_gate", "analysis",
         "analysis_gate", "validator"]  # fmt: skip


def test_one_node_per_agent_with_folded_llm_usage() -> None:
    g = graph("healthy")
    agents = {n.label: n for n in g.nodes if n.kind == "agent"}
    assert list(agents) == NODES
    assert (agents["planner"].llm_calls, agents["planner"].tokens) == (1, 500)
    assert (agents["research"].llm_calls, agents["research"].tokens) == (0, 0)
    assert all(a.status.value == "succeeded" for a in agents.values())
    kinds = [n.kind for n in g.nodes]
    assert kinds.count("memory_save") == 20 and kinds.count("memory_search") == 5
    assert kinds.count("tool") == 1 and kinds.count("validation") == 4 and "fault" not in kinds
    assert not any(n.is_root_cause or n.on_impact_path for n in g.nodes)


def test_every_edge_comes_from_a_recorded_dependency() -> None:
    for name in names():
        f = load(name)
        g = graph(name)
        owner_pairs = set()
        node_ids = {n.id for n in g.nodes}
        by_id = f.by_id()

        def owner(eid: object, by_id: dict = by_id, node_ids: set = node_ids) -> str | None:  # type: ignore[type-arg]
            e = by_id[eid]  # type: ignore[index]
            if str(e.event_id) in node_ids:
                return str(e.event_id)
            if e.parent_event_id and str(e.parent_event_id) in node_ids:
                return str(e.parent_event_id)
            return None

        for d in f.deps:
            owner_pairs.add((owner(d.depends_on_event_id), owner(d.event_id), d.kind))
        for edge in g.edges:
            if edge.derived:  # read off recorded search results; only where a link was not recorded
                assert name == "missing_link" and edge.id.startswith("derived:"), (name, edge.id)
                continue
            assert (edge.source, edge.target, edge.kind) in owner_pairs, (name, edge.id)


def test_poison_graph_marks_root_and_impact_path() -> None:
    g = graph("memory_poison")
    (root,) = [n for n in g.nodes if n.is_root_cause]
    assert root.kind == "memory_save" and root.is_injected and root.label == "scooter:volta-x1:range_km v1"
    path_nodes = [n for n in g.nodes if n.on_impact_path]
    assert sorted(n.kind for n in path_nodes) == ["agent", "agent", "memory_save", "memory_search", "validation"]
    assert {n.label for n in path_nodes if n.kind == "agent"} == {"analysis", "validator"}
    path_edges = [e for e in g.edges if e.on_impact_path]
    assert [e.kind for e in path_edges] == ["consumed", "consumed", "consumed", "parent"]
    assert [n.kind for n in g.nodes].count("fault") == 1


def test_missing_link_is_shown_as_derived_never_as_recorded() -> None:
    g = graph("missing_link")
    (root,) = [n for n in g.nodes if n.is_root_cause]
    searches = {n.id for n in g.nodes if n.kind == "memory_search"}
    to_search = [e for e in g.edges if e.source == root.id and e.target in searches]
    assert to_search and all(e.derived and e.id.startswith("derived:") for e in to_search)
    assert any(e.on_impact_path for e in to_search)
    # whereas the intact run does have that edge
    intact = graph("memory_poison")
    (iroot,) = [n for n in intact.nodes if n.is_root_cause]
    isearches = {n.id for n in intact.nodes if n.kind == "memory_search"}
    assert [e for e in intact.edges if e.source == iroot.id and e.target in isearches]


def test_failed_agent_node_takes_completed_status() -> None:
    g = graph("tool_error")
    research = next(n for n in g.nodes if n.kind == "agent" and n.label == "research")
    assert research.status.value == "failed"
    tool = next(n for n in g.nodes if n.kind == "tool")
    assert tool.is_root_cause and {"tool_exception", "injected"} <= set(tool.flags)


def test_graph_without_report() -> None:
    f = load("memory_poison")
    g = build_graph(f.events, f.deps, None)
    assert not any(n.is_root_cause or n.on_impact_path for n in g.nodes)
    assert len(g.nodes) == len(
        [
            e
            for e in f.events
            if e.event_type
            in {
                EventType.AGENT_STARTED,
                EventType.TOOL_CALL,
                EventType.MEMORY_SAVE,
                EventType.MEMORY_SEARCH,
                EventType.VALIDATION_RESULT,
                EventType.INJECTED_FAULT,
            }
        ]
    )
