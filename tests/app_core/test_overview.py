"""The Overview page model (ADR 0006): window filtering, daily buckets, savings, unknown costs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app_core.models import RunSummary
from app_core.overview import build_overview
from shared.errors import ValidationFailed
from shared.models import RunStatus, Saving

NOW = datetime(2026, 12, 19, 18, 0, tzinfo=UTC)


def summary(days_ago: float, status: RunStatus, tokens: int | None, cost: float | None, **kw: Any) -> RunSummary:
    return RunSummary(
        run_id=uuid4(), project_id="demo", task="t", status=status, is_sandbox=False, faults=[],
        started_at=NOW - timedelta(days=days_ago), ended_at=None, duration_ms=None, total_tokens=tokens,
        estimated_cost_usd=cost, root_cause_event_id=None, event_count=1, **kw,
    )  # fmt: skip


class Savings:
    def __init__(self, rows: list[Saving]) -> None:
        self.rows = rows

    def record(self, s: Saving) -> None: ...
    def last(self, run_id: Any, kind: str) -> None: ...
    def since(self, project_id: str, since: datetime) -> list[Saving]:
        return [r for r in self.rows if r.created_at >= since]


def saving(days_ago: float, kind: str, tokens: int, cost: float | None) -> Saving:
    return Saving(id=uuid4(), project_id="demo", run_id=uuid4(), kind=kind, tokens=tokens, cost_usd=cost,  # type: ignore[arg-type]
                  created_at=NOW - timedelta(days=days_ago))  # fmt: skip


def test_window_totals_daily_and_latest_failure() -> None:
    runs = [
        summary(0.1, RunStatus.FAILED, 2000, 0.002, root_cause_confidence="confirmed",
                root_cause_title="Poisoned memory fact", affected_steps=3, fault_labels=["Poisoned memory fact"]),
        summary(0.2, RunStatus.SUCCEEDED, 1800, 0.0018),
        summary(2.5, RunStatus.RUNNING, None, None),
        summary(3, RunStatus.FAILED, 1000, None, root_cause_confidence="suspected"),
        summary(20, RunStatus.SUCCEEDED, 9999, 1.0),  # outside the 7-day window
    ]  # fmt: skip
    o = build_overview(runs, Savings([saving(0.05, "replay", 2000, 0.002), saving(1, "resume", 500, None),
                                      saving(30, "replay", 7777, 1.0)]), "demo", 7, now=NOW)  # fmt: skip
    t = o.totals
    assert (t.total_runs, t.failed_runs, t.succeeded_runs, t.running_runs) == (4, 2, 1, 1)
    assert t.expected_tokens == 4800 and t.tokens_saved == 2500
    assert t.expected_cost_usd == pytest.approx(0.0038) and t.cost_saved_usd == pytest.approx(0.002)
    assert t.cost_complete is False  # one run used tokens but has no price
    assert len(o.daily) == 7 and o.daily[-1].date == NOW.date() and o.daily[0].date == NOW.date() - timedelta(days=6)
    assert o.daily[-1].runs == 2 and o.daily[-1].expected_tokens == 3800 and o.daily[-1].tokens_saved == 2000
    assert o.insights.replay_tokens_saved == 2000 and o.insights.resume_tokens_saved == 500
    assert (o.insights.root_cause_confirmed, o.insights.root_cause_suspected) == (1, 1)
    assert o.latest_failure is not None and o.latest_failure.root_cause_title == "Poisoned memory fact"
    assert o.latest_failure.affected_steps == 3


def test_empty_window_and_unknown_costs_stay_none() -> None:
    o = build_overview([], None, "demo", 30, now=NOW)
    assert o.totals.total_runs == 0 and o.totals.expected_cost_usd is None and o.totals.cost_saved_usd is None
    assert o.latest_failure is None and len(o.daily) == 30 and o.totals.cost_complete


def test_only_known_windows() -> None:
    with pytest.raises(ValidationFailed, match="7, 30, 90"):
        build_overview([], None, "demo", 14, now=NOW)
