from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ml_fixtures import load, names
from replay import build_replay
from shared.models import EventType

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("name", names())
def test_matches_committed_expectation(name: str) -> None:
    f = load(name)
    assert build_replay(f.run, f.events).model_dump(mode="json") == f.expected["replay"]


def test_snapshots_rebuild_state_from_diffs() -> None:
    f = load("healthy")
    t = build_replay(f.run, f.events)
    assert t.mode == "recorded" and len(t.steps) == len(f.events)
    assert [s.event.sequence for s in t.steps] == sorted(e.sequence or 0 for e in f.events)
    assert t.steps[0].state_snapshot == {"task": f.run.task}
    final = t.steps[-1].state_snapshot
    assert {"task", "plan", "products", "facts", "report", "validation", "gates", "attempts"} <= set(final)
    assert final["validation"]["verdict"] == "pass" and len(final["facts"]) == 20
    # reducer fields are rebuilt the way LangGraph merged them
    assert len(final["research_results"]) == 4  # appended by 4 parallel workers
    assert final["attempts"] == {"planner": 1, "research": 1, "analysis": 1}
    assert {g: v["verdict"] for g, v in final["gates"].items()} == {
        "planner": "pass",
        "research": "pass",
        "analysis": "pass",
    }
    # state only changes at state_update steps
    for prev, step in zip(t.steps, t.steps[1:], strict=False):
        if step.event.event_type is not EventType.STATE_UPDATE:
            assert step.state_snapshot == prev.state_snapshot
    assert [s.event.started_at for s in t.steps] == [
        e.started_at for e in sorted(f.events, key=lambda e: e.sequence or 0)
    ]


def test_poisoned_value_is_visible_in_replayed_state() -> None:
    f = load("memory_poison")
    final = build_replay(f.run, f.events).steps[-1].state_snapshot
    claims = {c["fact_key"]: c["value"] for c in final["report"]["claims"]}
    assert claims["scooter:volta-x1:range_km"] == "40"
    assert final["validation"]["verdict"] == "fail"


def test_corrupted_state_replays_without_the_removed_field() -> None:
    f = load("corrupt_state")
    assert "facts" not in build_replay(f.run, f.events).steps[-1].state_snapshot


def test_replay_is_read_only() -> None:
    f = load("healthy")
    before = [e.model_dump() for e in f.events]
    t = build_replay(f.run, f.events)
    t.steps[-1].state_snapshot["task"] = "changed"
    assert [e.model_dump() for e in f.events] == before
    assert build_replay(f.run, f.events).steps[-1].state_snapshot["task"] == f.run.task


def test_replay_touches_no_model_agent_runtime_or_memory() -> None:
    """Make openai, langgraph, agent_runtime and memory raise if imported, then run a full replay."""
    script = """
import importlib.abc, json, sys
BLOCKED = ("openai", "langgraph", "agent_runtime", "memory", "sqlalchemy", "observability")
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in BLOCKED:
            raise ImportError(f"replay touched {name}")
        return None
for mod in list(sys.modules):
    if mod.split(".")[0] in BLOCKED:
        del sys.modules[mod]
sys.meta_path.insert(0, Guard())
from shared.models import Event, Run
from replay import build_replay
raw = json.load(open(sys.argv[1]))
t = build_replay(Run.model_validate(raw["run"]), [Event.model_validate(e) for e in raw["events"]])
assert t.mode == "recorded" and len(t.steps) == len(raw["events"])
print("ok", len(t.steps))
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "packages")}
    out = subprocess.run(
        [sys.executable, "-c", script, str(ROOT / "tests/fixtures/runs/memory_poison.json")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith("ok ")
    assert json.loads((ROOT / "tests/fixtures/runs/memory_poison.json").read_text())["run"]["status"] == "failed"


def test_apply_update_follows_recorded_merge_rules() -> None:
    from replay import apply_update

    f = load("healthy")
    update = next(e for e in f.events if e.event_type is EventType.STATE_UPDATE)
    append = update.model_copy(
        update={
            "output_payload": {"r": [2], "d": {"b": 2}, "x": 1},
            "metadata": {"merge": {"r": "append", "d": "merge"}},
        }
    )
    assert apply_update({"r": [1], "d": {"a": 1}, "x": 0}, append) == {"r": [1, 2], "d": {"a": 1, "b": 2}, "x": 1}
    plain = append.model_copy(update={"metadata": {}})
    assert apply_update({"r": [1], "d": {"a": 1}}, plain) == {"r": [2], "d": {"b": 2}, "x": 1}


def test_corrupt_state_replay_shows_two_attempts() -> None:
    final = build_replay(load("corrupt_state").run, load("corrupt_state").events).steps[-1].state_snapshot
    assert final["attempts"]["research"] == 2 and "facts" not in final
    assert final["gates"]["research"]["verdict"] == "fail"
    assert len(final["research_results"]) == 8  # 4 workers × 2 attempts, appended
