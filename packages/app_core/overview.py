"""The dashboard's Overview page (ADR 0006): key metrics, daily usage, insights and the latest failure
for a time window, computed from recorded runs and recorded savings. Unknown values stay None."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app_core.models import RunSummary
from shared.errors import ValidationFailed
from shared.models import RunStatus
from shared.ports import SavingsRepository

WINDOWS = (7, 30, 90)


class OverviewTotals(BaseModel):
    total_runs: int
    failed_runs: int
    succeeded_runs: int
    running_runs: int
    awaiting_approval: int
    expected_tokens: int  # tokens the runs in the window used (runs with no recorded usage add 0)
    tokens_saved: int
    expected_cost_usd: float | None  # None when no run in the window could be priced
    cost_saved_usd: float | None
    cost_complete: bool  # False when some runs used tokens but could not be priced


class OverviewDay(BaseModel):
    date: date
    runs: int
    failed_runs: int
    expected_tokens: int
    tokens_saved: int
    expected_cost_usd: float | None
    cost_saved_usd: float | None


class OverviewInsights(BaseModel):
    replay_tokens_saved: int
    resume_tokens_saved: int
    cost_avoided_usd: float | None
    failures_needing_investigation: int  # failed runs in the window
    root_cause_confirmed: int
    root_cause_suspected: int


class LatestFailure(BaseModel):
    run_id: UUID
    task: str
    started_at: datetime
    is_sandbox: bool
    fault_labels: list[str]
    root_cause_title: str | None
    root_cause_confidence: Literal["confirmed", "suspected", "none"] | None
    affected_steps: int | None


class Overview(BaseModel):
    window_days: int
    since: datetime
    generated_at: datetime
    totals: OverviewTotals
    daily: list[OverviewDay]
    insights: OverviewInsights
    latest_failure: LatestFailure | None


def _sum(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(sum(known), 6) if known else None


def build_overview(
    summaries: list[RunSummary],
    savings: SavingsRepository | None,
    project_id: str,
    days: int,
    *,
    now: datetime | None = None,
) -> Overview:
    """`summaries`: runs of the project, newest first (any range; this filters to the window).
    Days are UTC calendar days; the window covers today and the `days - 1` days before it."""
    if days not in WINDOWS:
        raise ValidationFailed(f"days must be one of {', '.join(map(str, WINDOWS))}")
    now = now or datetime.now(UTC)
    first_day = now.date() - timedelta(days=days - 1)
    since = datetime.combine(first_day, datetime.min.time(), tzinfo=UTC)
    runs = [s for s in summaries if s.started_at >= since]
    saved = savings.since(project_id, since) if savings is not None else []

    by_day: dict[date, OverviewDay] = {
        first_day + timedelta(days=i): OverviewDay(
            date=first_day + timedelta(days=i),
            runs=0,
            failed_runs=0,
            expected_tokens=0,
            tokens_saved=0,
            expected_cost_usd=None,
            cost_saved_usd=None,
        )
        for i in range(days)
    }
    for s in runs:
        d = by_day.get(s.started_at.astimezone(UTC).date())
        if d is None:
            continue
        d.runs += 1
        d.failed_runs += int(s.status is RunStatus.FAILED)
        d.expected_tokens += s.total_tokens or 0
        d.expected_cost_usd = _sum([d.expected_cost_usd, s.estimated_cost_usd])
    for x in saved:
        d = by_day.get(x.created_at.astimezone(UTC).date())
        if d is None:
            continue
        d.tokens_saved += x.tokens
        d.cost_saved_usd = _sum([d.cost_saved_usd, x.cost_usd])

    failed = [s for s in runs if s.status is RunStatus.FAILED]
    expected_cost = _sum([s.estimated_cost_usd for s in runs])
    cost_saved = _sum([x.cost_usd for x in saved])
    latest = failed[0] if failed else None
    return Overview(
        window_days=days,
        since=since,
        generated_at=now,
        totals=OverviewTotals(
            total_runs=len(runs),
            failed_runs=len(failed),
            succeeded_runs=sum(s.status is RunStatus.SUCCEEDED for s in runs),
            running_runs=sum(s.status is RunStatus.RUNNING for s in runs),
            awaiting_approval=sum(s.awaiting_approval for s in runs),
            expected_tokens=sum(s.total_tokens or 0 for s in runs),
            tokens_saved=sum(x.tokens for x in saved),
            expected_cost_usd=expected_cost,
            cost_saved_usd=cost_saved,
            cost_complete=all(s.estimated_cost_usd is not None for s in runs if s.total_tokens),
        ),
        daily=[by_day[k] for k in sorted(by_day)],
        insights=OverviewInsights(
            replay_tokens_saved=sum(x.tokens for x in saved if x.kind == "replay"),
            resume_tokens_saved=sum(x.tokens for x in saved if x.kind == "resume"),
            cost_avoided_usd=cost_saved,
            failures_needing_investigation=len(failed),
            root_cause_confirmed=sum(s.root_cause_confidence == "confirmed" for s in failed),
            root_cause_suspected=sum(s.root_cause_confidence == "suspected" for s in failed),
        ),
        latest_failure=(
            LatestFailure(
                run_id=latest.run_id,
                task=latest.task,
                started_at=latest.started_at,
                is_sandbox=latest.is_sandbox,
                fault_labels=latest.fault_labels,
                root_cause_title=latest.root_cause_title,
                root_cause_confidence=latest.root_cause_confidence,
                affected_steps=latest.affected_steps,
            )
            if latest
            else None
        ),
    )
