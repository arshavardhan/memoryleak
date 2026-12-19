"""LangGraph wiring: Planner → Research → Analysis → Validator."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

import observability
from agent_runtime.dataset import Dataset
from agent_runtime.nodes import AnalysisNode, PlannerNode, ResearchNode, ValidatorNode
from agent_runtime.tools import make_search_products
from failure_injection import FaultPlan
from shared.models import Scope
from shared.ports import ChatModel, MemoryService


class WorkflowState(TypedDict, total=False):
    task: str
    plan: dict[str, Any]
    facts: list[str]
    report: dict[str, Any]
    validation: dict[str, Any]
    _provenance: dict[str, str]  # maintained by traced_node; nodes never touch it


Node = Callable[[Mapping[str, Any]], dict[str, Any]]

# (agent, fields it reads, fields it is responsible for writing)
AGENTS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("planner", ("task",), ("plan",)),
    ("research", ("task", "plan"), ("facts",)),
    ("analysis", ("task", "facts"), ("report",)),
    ("validator", ("task", "report"), ("validation",)),
)


def _with_state_faults(agent: str, node: Node, plan: FaultPlan) -> Node:
    def run(state: Mapping[str, Any]) -> dict[str, Any]:
        return plan.transform_state(agent, node(state))

    run.__name__ = f"{agent}_node"
    return run


def build_graph(chat: ChatModel, memory: MemoryService, scope: Scope, dataset: Dataset, plan: FaultPlan) -> Any:
    nodes: dict[str, Node] = {
        "planner": PlannerNode(chat),
        "research": ResearchNode(memory, scope, make_search_products(plan, dataset), plan),
        "analysis": AnalysisNode(chat, memory, scope, dataset, plan),
        "validator": ValidatorNode(dataset, plan),
    }
    graph = StateGraph(WorkflowState)
    previous = START
    for agent, reads, writes in AGENTS:
        traced = observability.traced_node(agent, reads=reads, writes=writes)(
            _with_state_faults(agent, nodes[agent], plan)
        )
        graph.add_node(agent, traced)
        graph.add_edge(previous, agent)
        previous = agent
    graph.add_edge(previous, END)
    return graph.compile()
