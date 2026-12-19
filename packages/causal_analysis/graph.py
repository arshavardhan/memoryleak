"""`build_graph`: one node per agent plus tool/memory/validation/fault nodes; edges only from
recorded dependencies. Pure; no I/O."""

from __future__ import annotations

from itertools import pairwise
from typing import Literal
from uuid import UUID

from causal_analysis.labels import label
from causal_analysis.links import LinkIndex
from shared.models import (
    Dependency,
    Event,
    EventStatus,
    EventType,
    GraphEdge,
    GraphNode,
    RootCauseReport,
    RunGraph,
)

NodeKind = Literal["agent", "tool", "memory_save", "memory_search", "validation", "fault"]

NODE_KINDS: dict[EventType, NodeKind] = {
    EventType.AGENT_STARTED: "agent",
    EventType.TOOL_CALL: "tool",
    EventType.MEMORY_SAVE: "memory_save",
    EventType.MEMORY_SEARCH: "memory_search",
    EventType.VALIDATION_RESULT: "validation",
    EventType.INJECTED_FAULT: "fault",
}


def _tokens(calls: list[Event]) -> int | None:
    if not calls:
        return 0
    if any(c.usage is None or c.usage.total_tokens is None for c in calls):
        return None
    return sum(c.usage.total_tokens or 0 for c in calls if c.usage)


def build_graph(events: list[Event], deps: list[Dependency], report: RootCauseReport | None) -> RunGraph:
    by_id = {e.event_id: e for e in events}

    def owner(event_id: UUID) -> UUID | None:
        e = by_id.get(event_id)
        if e is None:
            return None
        if e.event_type in NODE_KINDS:
            return e.event_id
        parent = by_id.get(e.parent_event_id) if e.parent_event_id else None
        if parent is not None and parent.event_type is EventType.AGENT_STARTED:
            return parent.event_id
        return None

    owned: dict[UUID, list[Event]] = {}
    for e in events:
        o = owner(e.event_id)
        if o is not None and o != e.event_id:
            owned.setdefault(o, []).append(e)

    path_nodes: list[UUID] = []
    for eid in report.impact_path if report else []:
        o = owner(eid)
        if o is not None and (not path_nodes or path_nodes[-1] != o):
            path_nodes.append(o)
    path_pairs = set(pairwise(path_nodes))
    root_node = owner(report.root_cause_event_id) if report and report.root_cause_event_id else None

    nodes: list[GraphNode] = []
    for e in sorted(events, key=lambda x: x.sequence or 0):
        kind = NODE_KINDS.get(e.event_type)
        if kind is None:
            continue
        inside = owned.get(e.event_id, [])
        status, flags, injected = e.status, list(e.flags), e.is_injected
        llm_calls = [x for x in inside if x.event_type is EventType.LLM_CALL]
        if kind == "agent":
            done = next((x for x in inside if x.event_type is EventType.AGENT_COMPLETED), None)
            status = done.status if done else EventStatus.STARTED
            for x in inside:
                if x.event_type in (EventType.AGENT_COMPLETED, EventType.STATE_UPDATE):
                    flags += [f for f in x.flags if f not in flags]
                    injected = injected or x.is_injected
        nodes.append(
            GraphNode(
                id=str(e.event_id),
                event_id=e.event_id,
                kind=kind,
                label=label(e),
                agent_name=e.agent_name,
                status=status,
                sequence=e.sequence or 0,
                flags=flags,
                is_root_cause=root_node == e.event_id,
                on_impact_path=e.event_id in path_nodes,
                is_injected=injected,
                llm_calls=len(llm_calls),
                tokens=_tokens(llm_calls) if kind == "agent" else None,
            )
        )

    edges: dict[str, GraphEdge] = {}
    for d in deps:
        src, tgt = owner(d.depends_on_event_id), owner(d.event_id)
        if src is None or tgt is None or src == tgt:
            continue
        edge_id = f"{d.kind}:{src}->{tgt}"
        edges.setdefault(
            edge_id,
            GraphEdge(
                id=edge_id,
                source=str(src),
                target=str(tgt),
                kind=d.kind,
                on_impact_path=(src, tgt) in path_pairs,
            ),
        )
    for consumer, producer in LinkIndex(events, deps).derived:
        src, tgt = owner(producer), owner(consumer)
        if src is None or tgt is None or src == tgt or f"consumed:{src}->{tgt}" in edges:
            continue
        edge_id = f"derived:{src}->{tgt}"
        edges[edge_id] = GraphEdge(
            id=edge_id,
            source=str(src),
            target=str(tgt),
            kind="consumed",
            on_impact_path=(src, tgt) in path_pairs,
            derived=True,
        )
    by_node = {n.id: n for n in nodes}
    for edge_id, g in list(edges.items()):
        source = by_node.get(g.source)
        if g.kind != "consumed" or source is None:
            continue
        what = "memory" if source.kind in ("memory_save", "memory_search") else "output"
        bad = " (poisoned)" if source.is_injected else " (failed)" if source.status is EventStatus.FAILED else ""
        edges[edge_id] = g.model_copy(update={"label": f"consumed {what}{bad}"})
    seq = {n.id: n.sequence for n in nodes}
    return RunGraph(nodes=nodes, edges=sorted(edges.values(), key=lambda g: (seq[g.source], seq[g.target], g.kind)))
