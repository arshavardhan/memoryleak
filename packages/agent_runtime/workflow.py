"""Runtime entry points (contract section 8, plus ADR 0004):

- `run_workflow(run_id, deps)`: run a new run to the end, or until it pauses for approval.
- `resume_workflow(run_id, deps, decision=...)`: continue a paused run with a person's decision,
  or a crashed run from its last checkpoint. Use `resume_check` first to know whether it can.

Neither raises to the caller once the run has started: failures are recorded on the run.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from langgraph.types import Command

import observability
from agent_runtime.dataset import Dataset, fact_key, load_dataset
from agent_runtime.graph import DEFAULT_MAX_ATTEMPTS, build_graph
from agent_runtime.resilience import GuardedChatModel, RunGuard, RunLimits
from failure_injection import FaultKind, FaultPlan
from shared.errors import ValidationFailed
from shared.models import Run, RunStatus, Scope
from shared.ports import ChatModel, EventRecorder, MemoryService, RunRepository

log = logging.getLogger(__name__)

BASELINE_USER = "baseline"


@dataclass(frozen=True)
class RuntimeDeps:
    runs: RunRepository
    chat: ChatModel
    memory: MemoryService
    recorder: EventRecorder | None = None  # None: observability.get_recorder() (see ADR 0002)
    checkpointer: Any = None  # a LangGraph checkpointer; required for approval and resume
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    max_concurrency: int | None = None  # parallel nodes per step (None: LangGraph's default pool)
    limits: RunLimits | None = None  # ADR 0005: deadline, LLM calls, tokens; cancel is checked with them
    preflight: Callable[[], None] | None = None  # ADR 0005: raise ProviderError when the model server is not ready
    guardrails: bool = True  # ADR 0005: input/output guardrails in Analysis


class CannotResume(ValidationFailed):
    """The run has nothing to resume (or no checkpoint to resume from)."""

    code = "cannot_resume"


def scope_for(run: Run) -> Scope:
    """Normal runs share `baseline`; sandbox runs get their own scope, so poison never leaks."""
    return Scope(project_id=run.project_id, user_id=f"sandbox-{run.run_id}" if run.is_sandbox else BASELINE_USER)


def fault_defaults(dataset: Dataset, task: str) -> dict[FaultKind, dict[str, Any]]:
    """Runtime defaults for fault params that depend on the demo data."""
    right = dataset.right_answer(dataset.budget_for(task)) or dataset.scooters[0]
    target = fact_key(right.slug, "range_km")
    return {
        FaultKind.MEMORY_POISON: {"fact_key": target, "value": 40},
        FaultKind.PROMPT_INJECTION: {"fact_key": target},
    }


def _config(run_id: UUID, ctx: observability.TraceContext, max_concurrency: int | None) -> dict[str, Any]:
    config: dict[str, Any] = {"configurable": {"thread_id": str(run_id), "trace": ctx}}
    if max_concurrency is not None:
        config["max_concurrency"] = max_concurrency
    return config


def _graph(run: Run, deps: RuntimeDeps, data: Dataset, *, guarded: bool = True) -> Any:
    plan = FaultPlan.from_specs(run.faults, defaults=fault_defaults(data, run.task))
    guard = RunGuard(run.run_id, deps.runs, deps.limits or RunLimits()) if guarded else None
    chat = GuardedChatModel(deps.chat, guard) if guard is not None else deps.chat
    return build_graph(
        chat,
        deps.memory,
        scope_for(run),
        data,
        plan,
        max_attempts=deps.max_attempts,
        require_approval=run.require_approval,
        checkpointer=deps.checkpointer,
        guard=guard,
        guardrails=deps.guardrails,
    )


def _load(run_id: UUID, deps: RuntimeDeps) -> Run | None:
    try:
        run = deps.runs.get(run_id)
    except Exception:
        log.exception("could not load run %s", run_id)
        return None
    if run is None:
        log.error("run %s not found", run_id)
    return run


def _drive(
    run: Run,
    deps: RuntimeDeps,
    graph: Any,
    ctx: observability.TraceContext | None,
    graph_input: Any,
) -> None:
    """Invoke the graph and settle the run: paused (awaiting approval), succeeded or failed."""
    status = RunStatus.FAILED
    output: dict[str, Any] | None = None
    paused = False
    try:
        if ctx is None:
            raise RuntimeError("trace context was not created")
        final = graph.invoke(graph_input, config=_config(run.run_id, ctx, deps.max_concurrency))
        if final.get("__interrupt__"):
            paused = True
            deps.runs.set_awaiting_approval(run.run_id, True)
            return
        validation = final.get("validation") or {}
        output = {"report": final.get("report"), "validation": validation, "gates": final.get("gates")}
        status = RunStatus.SUCCEEDED if validation.get("verdict") == "pass" else RunStatus.FAILED
    except Exception as exc:
        status = RunStatus.FAILED
        if ctx is not None:
            try:
                observability.record_error(ctx, exc)
            except Exception:
                log.exception("could not record error event for run %s", run.run_id)
        log.warning("run %s failed: %s: %s", run.run_id, type(exc).__name__, exc)
    finally:
        if not paused:
            if ctx is not None:
                try:
                    observability.finish_run(ctx, status, output)
                except Exception:
                    log.exception("could not record run_completed for run %s", run.run_id)
            try:
                deps.runs.finish(run.run_id, status)
            except Exception:
                log.exception("could not mark run %s as %s", run.run_id, status.value)


def run_workflow(run_id: UUID, deps: RuntimeDeps, *, dataset: Dataset | None = None) -> None:
    """Run the workflow for an existing run. Never raises to the caller."""
    run = _load(run_id, deps)
    if run is None:
        return
    data = dataset or load_dataset()
    scope = scope_for(run)
    initial: dict[str, Any] = {"task": run.task}
    ctx: observability.TraceContext | None = None
    graph: Any = None
    try:
        ctx = observability.start_run(
            run_id,
            run.project_id,
            input={
                "task": run.task,
                "state": initial,
                "faults": [f.model_dump(mode="json") for f in run.faults],
                "is_sandbox": run.is_sandbox,
                "scope": scope.model_dump(),
                "require_approval": run.require_approval,
                "max_attempts": deps.max_attempts,
            },
            recorder=deps.recorder,
        )
        if deps.preflight is not None:
            deps.preflight()
        graph = _graph(run, deps, data)
    except Exception as exc:  # model server down, bad fault params: a failed run, not a crash
        graph = _Raise(exc)
    trace = {"run_event_id": str(ctx.run_event_id), "trace_id": str(ctx.trace_id)} if ctx else {}
    _drive(run, deps, graph, ctx, {**initial, "_trace": trace})


class _Raise:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    def invoke(self, *_: Any, **__: Any) -> Any:
        raise self.exc


ResumeKind = Literal["approval", "crash"]


def resume_check(run_id: UUID, deps: RuntimeDeps, *, dataset: Dataset | None = None) -> tuple[ResumeKind, list[str]]:
    """What resuming this run would do: ("approval" | "crash", next nodes). Raises CannotResume."""
    if deps.checkpointer is None:
        raise CannotResume("resume needs the workflow checkpointer, which is not configured")
    run = deps.runs.get(run_id)
    if run is None:
        raise CannotResume(f"run {run_id} not found")
    snapshot = _graph(run, deps, dataset or load_dataset(), guarded=False).get_state(
        {"configurable": {"thread_id": str(run_id)}}
    )
    pending = list(snapshot.next or ())
    if run.cancel_requested:
        raise CannotResume("the run was cancelled")
    if run.awaiting_approval:
        return "approval", pending
    if run.status is RunStatus.RUNNING:
        raise CannotResume("the run is still running")
    if run.status is RunStatus.SUCCEEDED:
        raise CannotResume("the run already succeeded")
    if not pending:
        raise CannotResume("the run finished its workflow; there is no step left to resume")
    if not (snapshot.values or {}).get("_trace"):
        raise CannotResume("no checkpoint was saved for this run")
    return "crash", pending


def resume_workflow(
    run_id: UUID,
    deps: RuntimeDeps,
    *,
    decision: dict[str, Any] | None = None,
    dataset: Dataset | None = None,
) -> None:
    """Continue a run paused for approval (`decision` = {"decision": "approve"|"reject", "note"}),
    or a crashed run from its last checkpoint. Call `resume_check` first; never raises after that."""
    run = _load(run_id, deps)
    if run is None:
        return
    data = dataset or load_dataset()
    graph: Any = _graph(run, deps, data)
    values = graph.get_state({"configurable": {"thread_id": str(run_id)}}).values or {}
    trace = values.get("_trace") or {}
    ctx = observability.resume_run(
        run_id,
        run.project_id,
        run_event_id=UUID(trace["run_event_id"]),
        trace_id=UUID(trace["trace_id"]),
        recorder=deps.recorder,
    )
    if run.awaiting_approval:
        deps.runs.set_awaiting_approval(run_id, False)
        observability.record_resume(ctx, "approval", {"decision": (decision or {}).get("decision")})
        _drive(run, deps, graph, ctx, Command(resume=dict(decision or {})))
        return
    deps.runs.reopen(run_id)
    observability.record_resume(ctx, "crash", {})
    if deps.preflight is not None:
        try:
            deps.preflight()
        except Exception as exc:
            graph = _Raise(exc)
    _drive(run, deps, graph, ctx, None)
