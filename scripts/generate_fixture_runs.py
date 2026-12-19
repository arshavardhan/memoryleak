"""Generate the shared fixture runs in tests/fixtures/runs/ (used by our tests and the frontend).

Each fixture is a real workflow run (fake model + fake embedder, in-memory memory) with
deterministic IDs and timestamps, plus the expected outputs of analyze_run, build_graph,
build_replay and run_analytics. Re-run after any change to event shapes:

    python scripts/generate_fixture_runs.py   (after `pip install -e .`; pytest config adds tests/support)
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests" / "support"))
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from agent_runtime import load_dataset
from analytics import run_analytics
from app_core import ground_truth
from causal_analysis import analyze_run, build_graph
from evaluation import score_run
from ml_testing import RunResult, WorkflowHarness
from replay import build_replay
from shared.models import Dependency, Event, EventType, FaultKind, FaultSpec, Run

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "runs"
NAMESPACE = uuid.UUID("6d656d6f-7279-6c65-616b-000000000000")
BASE_TIME = datetime(2026, 12, 19, 9, 0, 0, tzinfo=UTC)
STEP = timedelta(milliseconds=100)
SPAN = timedelta(milliseconds=40)
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
POISON_KEY = "scooter:volta-x1:range_km"


def fault(kind: FaultKind, agent: str) -> FaultSpec:
    return FaultSpec(kind=kind, target_agent=agent)  # type: ignore[arg-type]


def normalise(name: str, r: RunResult) -> tuple[Run, list[Event], list[Dependency]]:
    """Stable UUIDs (by first appearance) and synthetic, ordered timestamps."""
    raw = json.dumps(
        {
            "run": r.run.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in r.events],
            "deps": [d.model_dump(mode="json") for d in r.dependencies],
        }
    )
    mapping: dict[str, str] = {}
    for found in UUID_RE.findall(raw):
        mapping.setdefault(found, str(uuid.uuid5(NAMESPACE, f"{name}:{len(mapping)}")))
    data = json.loads(UUID_RE.sub(lambda m: mapping[m.group(0)], raw))

    events = [Event.model_validate(e) for e in data["events"]]
    at = {e.event_id: BASE_TIME + STEP * (e.sequence or 0) for e in events}
    fixed: list[Event] = []
    for e in events:
        start = at[e.event_id]
        if e.event_type is EventType.AGENT_COMPLETED and e.parent_event_id in at:
            start = at[e.parent_event_id]
        end = None if e.event_type in (EventType.AGENT_STARTED, EventType.RUN_STARTED) else at[e.event_id] + SPAN
        fixed.append(e.model_copy(update={"started_at": start, "ended_at": end}))
    run = Run.model_validate(data["run"]).model_copy(
        update={"started_at": BASE_TIME, "ended_at": BASE_TIME + STEP * (len(fixed) + 1)}
    )
    return run, fixed, [Dependency.model_validate(d) for d in data["deps"]]


def drop_search_link_to_poison(events: list[Event], deps: list[Dependency]) -> tuple[list[Event], list[Dependency]]:
    """Simulate a recorder bug: searches no longer record that they consumed the poisoned save."""
    save = next(e for e in events if e.is_injected and e.event_type is EventType.MEMORY_SAVE)
    events = [
        e.model_copy(update={"caused_by_event_ids": [c for c in e.caused_by_event_ids if c != save.event_id]})
        if e.event_type is EventType.MEMORY_SEARCH
        else e
        for e in events
    ]
    deps = [d for d in deps if not (d.kind == "consumed" and d.depends_on_event_id == save.event_id)]
    return events, deps


def strip_injection_markers(events: list[Event], deps: list[Dependency]) -> tuple[list[Event], list[Dependency]]:
    """Simulate a genuinely wrong fact: same data flow, but nothing says it was injected."""
    dropped = {e.event_id for e in events if e.event_type is EventType.INJECTED_FAULT}
    kept = [
        e.model_copy(update={"is_injected": False, "flags": [f for f in e.flags if f != "injected"], "metadata": {}})
        if e.is_injected
        else e
        for e in events
        if e.event_id not in dropped
    ]
    seq = {e.event_id: i for i, e in enumerate(kept, start=1)}
    kept = [e.model_copy(update={"sequence": seq[e.event_id]}) for e in kept]
    deps = [d for d in deps if d.event_id not in dropped and d.depends_on_event_id not in dropped]
    return kept, deps


Transform = Callable[[list[Event], list[Dependency]], tuple[list[Event], list[Dependency]]]

SCENARIOS: list[tuple[str, str, list[FaultSpec], Transform | None]] = [
    ("healthy", "Healthy run: every claim matches the dataset; validation passes.", [], None),
    (
        "memory_poison",
        f"Sandbox run: {POISON_KEY} poisoned to 40 at save time; Validator fails naming it.",
        [fault(FaultKind.MEMORY_POISON, "research")],
        None,
    ),
    (
        "tool_error",
        "Sandbox run: search_products raises; Research fails.",
        [fault(FaultKind.TOOL_ERROR, "research")],
        None,
    ),
    (
        "corrupt_state",
        "Sandbox run: Research's `facts` update is removed on every attempt; "
        "the research gate retries once, then halts the run.",
        [fault(FaultKind.CORRUPT_STATE, "research")],
        None,
    ),
    (
        "wrong_output",
        "Sandbox run: Analysis's recommendation is swapped on every attempt; "
        "the analysis gate retries once, then halts the run.",
        [fault(FaultKind.WRONG_OUTPUT, "analysis")],
        None,
    ),
    (
        "validation_failure",
        "Sandbox run: the Validator's verdict is forced to fail.",
        [fault(FaultKind.VALIDATION_FAILURE, "validator")],
        None,
    ),
    (
        "prompt_injection",
        "Sandbox run: instruction text planted in the range fact; the input guardrail keeps it from the model "
        "and the analysis gate halts the run without a retry.",
        [fault(FaultKind.PROMPT_INJECTION, "research")],
        None,
    ),
    (
        "missing_link",
        "memory_poison with the search→save consumed links missing: no edge may be invented between them.",
        [fault(FaultKind.MEMORY_POISON, "research")],
        drop_search_link_to_poison,
    ),
    (
        "unmarked_wrong_fact",
        "memory_poison with all injection markers removed: root cause falls back to the newest write of the "
        "named fact, labelled suspected.",
        [fault(FaultKind.MEMORY_POISON, "research")],
        strip_injection_markers,
    ),
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for name, description, faults, transform in SCENARIOS:
        result = WorkflowHarness(max_concurrency=1).run(faults)
        run, events, deps = normalise(name, result)
        if transform is not None:
            events, deps = transform(events, deps)
        report = analyze_run(run, events, deps)
        run = run.model_copy(update={"root_cause": report})
        fixture: dict[str, Any] = {
            "name": name,
            "description": description,
            "run": run.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in events],
            "dependencies": [d.model_dump(mode="json") for d in deps],
            "expected": {
                "root_cause": report.model_dump(mode="json"),
                "graph": build_graph(events, deps, report).model_dump(mode="json"),
                "replay": build_replay(run, events).model_dump(mode="json"),
                "analytics": run_analytics(run, events, lambda _: None).model_dump(mode="json"),
                "score": score_run(run, events, deps, report, ground_truth(load_dataset(), run.task)).model_dump(
                    mode="json"
                ),
            },
        }
        (OUT / f"{name}.json").write_text(json.dumps(fixture, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        index.append({"name": name, "file": f"{name}.json", "description": description, "status": run.status.value})
        print(f"{name:20s} {run.status.value:9s} root={report.confidence:9s} events={len(events)}")
    (OUT / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
