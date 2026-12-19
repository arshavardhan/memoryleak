from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from analytics import run_analytics
from ml_fixtures import load, names
from shared.models import Event, EventStatus, EventType, Pricing, Run, RunStatus, Usage

PRICE = Pricing(
    model_name="fake-chat",
    input_usd_per_1m=0.15,
    output_usd_per_1m=0.60,
    version="test-2026-12",
    effective_date="2026-12-01",
    source_url="https://example.invalid/pricing",
)


def priced(name: str) -> Pricing | None:
    return PRICE if name == "fake-chat" else None


@pytest.mark.parametrize("name", names())
def test_matches_committed_expectation(name: str) -> None:
    f = load(name)
    assert run_analytics(f.run, f.events, lambda _: None).model_dump(mode="json") == f.expected["analytics"]


def test_full_usage_known_calculation() -> None:
    f = load("healthy")
    a = run_analytics(f.run, f.events, priced)
    agents = {m.agent_name: m for m in a.per_agent}
    assert list(agents) == [
        "planner",
        "plan_gate",
        "research",
        "research_gate",
        "analysis",
        "analysis_gate",
        "validator",
    ]
    assert (agents["research"].executions, agents["research"].attempts) == (6, 1)  # lookup + 4 workers + join
    assert (agents["planner"].llm_calls, agents["planner"].input_tokens, agents["planner"].output_tokens) == (
        1,
        420,
        80,
    )
    assert (a.input_tokens, a.output_tokens) == (840, 160)
    # 840 × 0.15 / 1M + 160 × 0.60 / 1M = 0.000126 + 0.000096
    assert a.estimated_cost_usd == pytest.approx(0.000222)
    assert agents["planner"].estimated_cost_usd == pytest.approx(0.000111)
    assert agents["research"].estimated_cost_usd == 0.0 and agents["research"].input_tokens == 0
    assert a.pricing_version == "test-2026-12"
    assert (agents["research"].tool_calls, agents["planner"].tool_latency_ms) == (1, None)
    assert agents["research"].tool_latency_ms == 40  # fixture spans last 40 ms
    seqs = {e.event_type: e for e in f.events}
    assert a.duration_ms == round(
        (seqs[EventType.RUN_COMPLETED].ended_at - f.events[0].started_at).total_seconds() * 1000
    )


def test_no_pricing_means_no_cost_but_tokens_remain() -> None:
    f = load("healthy")
    a = run_analytics(f.run, f.events, lambda _: None)
    assert a.estimated_cost_usd is None and a.pricing_version is None
    assert a.input_tokens == 840


T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _events(usages: list[Usage | None]) -> list[Event]:
    run_id, trace = uuid4(), uuid4()
    base = dict(run_id=run_id, project_id="p", trace_id=trace)
    start = Event(
        event_id=uuid4(),
        sequence=1,
        event_type=EventType.AGENT_STARTED,
        status=EventStatus.STARTED,
        agent_name="planner",
        started_at=T0,
        **base,
    )  # type: ignore[arg-type]
    calls = [
        Event(
            event_id=uuid4(),
            sequence=i + 2,
            parent_event_id=start.event_id,
            event_type=EventType.LLM_CALL,
            status=EventStatus.SUCCEEDED,
            agent_name="planner",
            model_name="fake-chat",
            usage=u,
            metadata={"retries": 1},
            started_at=T0,
            ended_at=T0 + timedelta(seconds=1),
            **base,
        )  # type: ignore[arg-type]
        for i, u in enumerate(usages)
    ]
    done = Event(
        event_id=uuid4(),
        sequence=len(usages) + 2,
        parent_event_id=start.event_id,
        event_type=EventType.AGENT_COMPLETED,
        status=EventStatus.SUCCEEDED,
        agent_name="planner",
        started_at=T0,
        ended_at=T0 + timedelta(milliseconds=2500),
        **base,
    )  # type: ignore[arg-type]
    return [start, *calls, done]


def _run() -> Run:
    return Run(run_id=uuid4(), project_id="p", task="t", status=RunStatus.SUCCEEDED, is_sandbox=False, started_at=T0)


def test_partial_usage_keeps_tokens_and_cost_unknown() -> None:
    events = _events([Usage(input_tokens=10, output_tokens=5, total_tokens=15), None])
    a = run_analytics(_run(), events, priced)
    (m,) = a.per_agent
    assert (m.llm_calls, m.retries, m.input_tokens, m.output_tokens, m.estimated_cost_usd) == (2, 2, None, None, None)
    assert m.duration_ms == 2500
    assert (a.input_tokens, a.estimated_cost_usd) == (None, None)


def test_usage_with_missing_field_is_unknown() -> None:
    (m,) = run_analytics(_run(), _events([Usage(input_tokens=10)]), priced).per_agent
    assert (m.input_tokens, m.output_tokens, m.estimated_cost_usd) == (10, None, None)


def test_durations_unknown_without_timestamps() -> None:
    events = _events([])
    events[-1] = events[-1].model_copy(update={"ended_at": None})
    a = run_analytics(_run(), events, priced)
    assert a.per_agent[0].duration_ms is None and a.duration_ms is None


def test_parallel_workers_count_once_in_busy_time() -> None:
    from analytics import _busy_ms

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    ms = timedelta(milliseconds=1)
    assert _busy_ms([(t0, t0 + 100 * ms), (t0 + 50 * ms, t0 + 120 * ms), (t0 + 200 * ms, t0 + 210 * ms)]) == 130


def test_retried_step_reports_its_attempts() -> None:
    f = load("wrong_output")
    agents = {m.agent_name: m for m in run_analytics(f.run, f.events, lambda _: None).per_agent}
    assert (agents["analysis"].executions, agents["analysis"].attempts, agents["analysis"].llm_calls) == (2, 2, 2)
