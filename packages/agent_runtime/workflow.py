"""`run_workflow(run_id, deps)`: the runtime entry point (contract section 8)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import observability
from agent_runtime.dataset import Dataset, fact_key, load_dataset
from agent_runtime.graph import build_graph
from failure_injection import FaultKind, FaultPlan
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


def scope_for(run: Run) -> Scope:
    """Normal runs share `baseline`; sandbox runs get their own scope, so poison never leaks."""
    return Scope(project_id=run.project_id, user_id=f"sandbox-{run.run_id}" if run.is_sandbox else BASELINE_USER)


def fault_defaults(dataset: Dataset, task: str) -> dict[FaultKind, dict[str, Any]]:
    """Runtime defaults for fault params that depend on the demo data."""
    right = dataset.right_answer(dataset.budget_for(task)) or dataset.scooters[0]
    return {FaultKind.MEMORY_POISON: {"fact_key": fact_key(right.slug, "range_km"), "value": 40}}


def run_workflow(run_id: UUID, deps: RuntimeDeps, *, dataset: Dataset | None = None) -> None:
    """Run the four-agent workflow for an existing run. Never raises to the caller."""
    try:
        run = deps.runs.get(run_id)
    except Exception:
        log.exception("run_workflow: could not load run %s", run_id)
        return
    if run is None:
        log.error("run_workflow: run %s not found", run_id)
        return

    data = dataset or load_dataset()
    scope = scope_for(run)
    initial: dict[str, Any] = {"task": run.task}
    status = RunStatus.FAILED
    output: dict[str, Any] | None = None
    ctx: observability.TraceContext | None = None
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
            },
            recorder=deps.recorder,
        )
        plan = FaultPlan.from_specs(run.faults, defaults=fault_defaults(data, run.task))
        graph = build_graph(deps.chat, deps.memory, scope, data, plan)
        final = graph.invoke(dict(initial), config=observability.trace_config(ctx))
        validation = final.get("validation") or {}
        output = {"report": final.get("report"), "validation": validation}
        status = RunStatus.SUCCEEDED if validation.get("verdict") == "pass" else RunStatus.FAILED
    except Exception as exc:
        status = RunStatus.FAILED
        if ctx is not None:
            try:
                observability.record_error(ctx, exc)
            except Exception:
                log.exception("run_workflow: could not record error event for run %s", run_id)
        log.warning("run_workflow: run %s failed: %s: %s", run_id, type(exc).__name__, exc)
    finally:
        if ctx is not None:
            try:
                observability.finish_run(ctx, status, output)
            except Exception:
                log.exception("run_workflow: could not record run_completed for run %s", run_id)
        try:
            deps.runs.finish(run_id, status)
        except Exception:
            log.exception("run_workflow: could not mark run %s as %s", run_id, status.value)
