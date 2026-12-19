"""Recorded replay: rebuild state at every step from saved events. Pure and read-only:
imports only `shared`, never calls a model, a tool or memory."""

from __future__ import annotations

import copy
from typing import Any

from shared.models import Event, EventType, ReplayStep, ReplayTimeline, Run


def initial_state(events: list[Event]) -> dict[str, Any]:
    """The state recorded on `run_started` (its `input_payload["state"]`, or the whole input)."""
    started = next((e for e in events if e.event_type is EventType.RUN_STARTED), None)
    if started is None or started.input_payload is None:
        return {}
    state = started.input_payload.get("state", started.input_payload)
    return copy.deepcopy(state) if isinstance(state, dict) else {}


def apply_update(state: dict[str, Any], event: Event) -> dict[str, Any]:
    """Apply one recorded state_update the way LangGraph did: fields named in `metadata.merge` are
    reducer fields ("append": list concatenation, "merge": dict merge); every other field overwrites."""
    rules = event.metadata.get("merge") or {}
    out = dict(state)
    for key, value in copy.deepcopy(event.output_payload or {}).items():
        rule = rules.get(key) if isinstance(rules, dict) else None
        old = out.get(key)
        if rule == "append" and isinstance(value, list):
            out[key] = [*(old if isinstance(old, list) else []), *value]
        elif rule == "merge" and isinstance(value, dict):
            out[key] = {**(old if isinstance(old, dict) else {}), **value}
        else:
            out[key] = value
    return out


def build_replay(run: Run, events: list[Event]) -> ReplayTimeline:
    ordered = sorted(events, key=lambda e: e.sequence or 0)
    state = initial_state(ordered)
    steps: list[ReplayStep] = []
    for index, event in enumerate(ordered):
        if event.event_type is EventType.STATE_UPDATE and event.output_payload:
            state = apply_update(state, event)
        steps.append(ReplayStep(index=index, event=event, state_snapshot=copy.deepcopy(state)))
    return ReplayTimeline(run_id=run.run_id, mode="recorded", steps=steps)


__all__ = ["apply_update", "build_replay", "initial_state"]
