"""Load the shared fixture runs (tests/fixtures/runs/*.json) as contract models."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any
from uuid import UUID

from shared.models import Dependency, Event, EventType, Run

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "runs"


@dataclass(frozen=True)
class Fixture:
    name: str
    run: Run
    events: list[Event]
    deps: list[Dependency]
    expected: dict[str, Any]

    def by_id(self) -> dict[UUID, Event]:
        return {e.event_id: e for e in self.events}

    def of(self, event_type: EventType, agent: str | None = None) -> list[Event]:
        return [e for e in self.events if e.event_type is event_type and (agent is None or e.agent_name == agent)]


def names() -> list[str]:
    return [entry["name"] for entry in json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))]


@cache
def load(name: str) -> Fixture:
    raw = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return Fixture(
        name=name,
        run=Run.model_validate(raw["run"]),
        events=[Event.model_validate(e) for e in raw["events"]],
        deps=[Dependency.model_validate(d) for d in raw["dependencies"]],
        expected=raw["expected"],
    )
