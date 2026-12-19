"""LangGraph wiring: a validated, retrying, checkpointed workflow.

    planner → plan_gate ─┬─ pass → research ─(Send × N)→ research_worker ─→ research_join → research_gate
                         ├─ retry → planner (with the gate's problems as feedback)
                         └─ fail  → END (validation failed, halted at the gate)
    research_gate ─ pass → analysis → analysis_gate ─ pass → [approval] → validator → END
    (each gate: retry → back to its step; fail → END)

`approval` exists only when the run asks for it: it pauses the graph with `interrupt()` until a
person approves or rejects. A checkpointer (SQLite, thread_id = run_id) makes the pause durable and
lets a crashed run resume from its last completed step.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Mapping
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

import observability
from agent_runtime.dataset import Dataset
from agent_runtime.gates import AnalysisGate, PlanGate, ResearchGate
from agent_runtime.nodes import (
    AnalysisNode,
    PlannerNode,
    ResearchJoin,
    ResearchNode,
    ResearchWorker,
    ValidatorNode,
)
from agent_runtime.resilience import RunGuard
from agent_runtime.tools import make_search_products
from failure_injection import FaultPlan
from shared.models import EventType, Scope
from shared.ports import ChatModel, MemoryService

DEFAULT_MAX_ATTEMPTS = 2  # one retry per step: enough to recover a small local model's slip


def merge_dicts(left: Mapping[str, Any] | None, right: Mapping[str, Any] | None) -> dict[str, Any]:
    return {**(left or {}), **(right or {})}


class WorkflowState(TypedDict, total=False):
    task: str
    plan: dict[str, Any] | None
    products: list[dict[str, Any]]
    research_results: Annotated[list[dict[str, Any]], operator.add]  # parallel workers append
    facts: list[str]
    retrieved: dict[str, str]
    memory_warnings: list[dict[str, Any]]
    guard_blocked: list[dict[str, Any]]
    report: dict[str, Any] | None
    attempts: Annotated[dict[str, int], merge_dicts]
    gates: Annotated[dict[str, dict[str, Any]], merge_dicts]
    feedback: Annotated[dict[str, list[dict[str, Any]]], merge_dicts]
    step_errors: Annotated[dict[str, str | None], merge_dicts]
    approval: dict[str, Any]
    validation: dict[str, Any]
    _provenance: Annotated[dict[str, Any], observability.merge_provenance]  # maintained by traced_node
    _trace: dict[str, str]  # run_started id + trace id, so a resumed run continues the same trace


class WorkerState(TypedDict, total=False):
    task: str
    product: dict[str, Any]
    attempts: dict[str, int]
    _provenance: dict[str, Any]


Node = Callable[[Mapping[str, Any]], dict[str, Any]]

ANALYSIS_GATE_READS = ("report", "retrieved", "guard_blocked", "step_errors")

# (node, agent, step, counts an attempt, fields it reads, fields it writes, merged fields)
NODES: tuple[tuple[str, str, str | None, bool, tuple[str, ...], tuple[str, ...], dict[str, str]], ...] = (
    ("planner", "planner", "planner", True, ("task", "feedback"), ("plan",), {}),
    ("plan_gate", "plan_gate", "planner", False, ("plan", "step_errors"), (), {}),
    ("research", "research", "research", True, ("task", "plan"), ("products",), {}),
    ("research_worker", "research", "research", False, ("product",), (), {"research_results": "append"}),
    ("research_join", "research", "research", False, ("research_results",), ("facts",), {}),
    ("research_gate", "research_gate", "research", False, ("products", "facts"), (), {}),
    ("analysis", "analysis", "analysis", True, ("task", "facts", "feedback"), ("report",), {}),
    ("analysis_gate", "analysis_gate", "analysis", False, ANALYSIS_GATE_READS, (), {}),
    ("approval", "approval", None, False, ("report", "gates"), ("approval",), {}),
    ("validator", "validator", None, False, ("task", "report"), ("validation",), {}),
)
_DICT_MERGES = {"gates": "merge", "feedback": "merge", "step_errors": "merge"}

# Kept for callers that list the agents in order.
AGENTS = tuple((n, reads, writes) for n, a, _, _, reads, writes, _ in NODES if n == a)


def _guarded(name: str, node: Node, guard: RunGuard | None) -> Node:
    """Check the run's limits and cancel flag before the node does any work."""
    if guard is None:
        return node

    def run(state: Mapping[str, Any]) -> dict[str, Any]:
        guard.check(f"node {name}")
        return node(state)

    run.__name__ = f"{name}_guarded"
    return run


def _with_state_faults(agent: str, node: Node, plan: FaultPlan) -> Node:
    def run(state: Mapping[str, Any]) -> dict[str, Any]:
        return plan.transform_state(agent, node(state))

    run.__name__ = f"{agent}_node"
    return run


class Approval:
    """Human-in-the-loop: pause until a person decides. Reject → the run fails, recorded as such."""

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        report = state.get("report") or {}
        answer = interrupt(
            {"question": "Approve this recommendation?", "recommended_scooter": report.get("recommended_scooter"),
             "summary": report.get("summary"), "gates": state.get("gates")}
        )  # fmt: skip
        decision = str((answer or {}).get("decision", "")).lower()
        note = (answer or {}).get("note")
        approved = decision == "approve"
        with observability.span(EventType.VALIDATION_RESULT, input={"gate": "human_approval"}) as sp:
            result: dict[str, Any] = {
                "gate": "human_approval",
                "verdict": "pass" if approved else "fail",
                "decision": decision,
                "note": note,
                "failed_claims": [],
            }
            sp.set_output(result)
            if not approved:
                sp.fail("RejectedByReviewer", note or "a reviewer rejected the recommendation",
                        flags=["rejected_by_reviewer"])  # fmt: skip
        update: dict[str, Any] = {"approval": {"decision": decision, "note": note}}
        if not approved:
            update["validation"] = {"verdict": "fail", "failed_claims": [], "halted_at": "human_approval",
                                    "note": note}  # fmt: skip
        return update


def _route(step: str, on_pass: str) -> Callable[[Mapping[str, Any]], str]:
    def route(state: Mapping[str, Any]) -> str:
        verdict = ((state.get("gates") or {}).get(step) or {}).get("verdict")
        return on_pass if verdict == "pass" else step if verdict == "retry" else END

    route.__name__ = f"route_after_{step}_gate"
    return route


def _fan_out(state: Mapping[str, Any]) -> list[Send] | str:
    products = state.get("products") or []
    if not products:
        return "research_join"
    payload = {"task": state["task"], "attempts": dict(state.get("attempts") or {}),
               "_provenance": {"product": (state.get("_provenance") or {}).get("products")}}  # fmt: skip
    return [Send("research_worker", {**payload, "product": p}) for p in products]


def _after_approval(state: Mapping[str, Any]) -> str:
    return "validator" if (state.get("approval") or {}).get("decision") == "approve" else END


def build_graph(
    chat: ChatModel,
    memory: MemoryService,
    scope: Scope,
    dataset: Dataset,
    plan: FaultPlan,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    require_approval: bool = False,
    checkpointer: Any = None,
    guard: RunGuard | None = None,
    guardrails: bool = True,
) -> Any:
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    impl: dict[str, Node] = {
        "planner": PlannerNode(chat),
        "plan_gate": PlanGate("planner", max_attempts, name="plan_gate"),
        "research": ResearchNode(make_search_products(plan, dataset)),
        "research_worker": ResearchWorker(memory, scope, plan),
        "research_join": ResearchJoin(),
        "research_gate": ResearchGate("research", max_attempts),
        "analysis": AnalysisNode(chat, memory, scope, dataset, plan, guardrails=guardrails),
        "analysis_gate": AnalysisGate("analysis", max_attempts, dataset.budget_for),
        "approval": Approval(),
        "validator": ValidatorNode(dataset, plan),
    }
    graph = StateGraph(WorkflowState)
    for name, agent, step, counts, reads, writes, merges in NODES:
        if name == "approval" and not require_approval:
            continue
        merge = {**merges, **_DICT_MERGES}
        traced = observability.traced_node(
            agent, reads=reads, writes=writes, node_name=name, step=step, counts_attempt=counts, merge=merge
        )(_with_state_faults(agent, _guarded(name, impl[name], guard), plan))
        if name == "research_worker":
            graph.add_node(name, traced, input_schema=WorkerState)
        else:
            graph.add_node(name, traced)

    after_analysis = "approval" if require_approval else "validator"
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "plan_gate")
    graph.add_conditional_edges("plan_gate", _route("planner", "research"), ["research", "planner", END])
    graph.add_conditional_edges("research", _fan_out, ["research_worker", "research_join"])
    graph.add_edge("research_worker", "research_join")
    graph.add_edge("research_join", "research_gate")
    graph.add_conditional_edges("research_gate", _route("research", "analysis"), ["analysis", "research", END])
    graph.add_edge("analysis", "analysis_gate")
    graph.add_conditional_edges("analysis_gate", _route("analysis", after_analysis), [after_analysis, "analysis", END])
    if require_approval:
        graph.add_conditional_edges("approval", _after_approval, ["validator", END])
    graph.add_edge("validator", END)
    return graph.compile(checkpointer=checkpointer)
