"""Per-run and per-agent metrics. Pure: durations from timestamps only; unknown stays None.

Conventions (documented in docs/agents/analytics.md):
- tokens: summed only when every LLM call reported them; an agent with no LLM calls has 0.
- cost: tokens × price per 1M tokens; None when any call lacks tokens or pricing; 0.0 with no calls.
- tool_latency_ms: sum of tool-call durations; None when the agent made no tool calls.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from shared.models import AgentMetrics, Event, EventType, Pricing, Run, RunAnalytics

PricingLookup = Callable[[str], Pricing | None]


def _ms(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() * 1000)


def _sum(values: list[int | None]) -> int | None:
    return None if any(v is None for v in values) else sum(v for v in values if v is not None)


def _tokens(calls: list[Event], field: str) -> int | None:
    return _sum([getattr(c.usage, field) if c.usage else None for c in calls])


def _cost(calls: list[Event], pricing: PricingLookup, versions: set[str]) -> float | None:
    total = 0.0
    for c in calls:
        price = pricing(c.model_name) if c.model_name else None
        if price is None or c.usage is None or c.usage.input_tokens is None or c.usage.output_tokens is None:
            return None
        versions.add(price.version)
        total += (
            c.usage.input_tokens / 1e6 * price.input_usd_per_1m + c.usage.output_tokens / 1e6 * price.output_usd_per_1m
        )
    return total


def run_analytics(run: Run, events: list[Event], pricing: PricingLookup) -> RunAnalytics:
    ordered = sorted(events, key=lambda e: e.sequence or 0)
    children: dict[object, list[Event]] = {}
    for e in ordered:
        children.setdefault(e.parent_event_id, []).append(e)

    versions: set[str] = set()
    per_agent: list[AgentMetrics] = []
    for started in (e for e in ordered if e.event_type is EventType.AGENT_STARTED):
        inside = children.get(started.event_id, [])
        done = next((e for e in inside if e.event_type is EventType.AGENT_COMPLETED), None)
        llm = [e for e in inside if e.event_type is EventType.LLM_CALL]
        tools = [e for e in inside if e.event_type is EventType.TOOL_CALL]
        per_agent.append(
            AgentMetrics(
                agent_name=started.agent_name or "unknown",
                duration_ms=_ms(started.started_at, done.ended_at if done else None),
                llm_calls=len(llm),
                tool_calls=len(tools),
                retries=sum(int(e.metadata.get("retries", 0) or 0) for e in llm),
                input_tokens=_tokens(llm, "input_tokens"),
                output_tokens=_tokens(llm, "output_tokens"),
                estimated_cost_usd=_cost(llm, pricing, versions),
                tool_latency_ms=_sum([_ms(t.started_at, t.ended_at) for t in tools]) if tools else None,
            )
        )

    run_started = next((e for e in ordered if e.event_type is EventType.RUN_STARTED), None)
    run_done = next((e for e in reversed(ordered) if e.event_type is EventType.RUN_COMPLETED), None)
    costs = [a.estimated_cost_usd for a in per_agent]
    return RunAnalytics(
        run_id=run.run_id,
        duration_ms=_ms(
            run_started.started_at if run_started else None,
            (run_done.ended_at or run_done.started_at) if run_done else None,
        ),
        input_tokens=_sum([a.input_tokens for a in per_agent]),
        output_tokens=_sum([a.output_tokens for a in per_agent]),
        estimated_cost_usd=None if any(c is None for c in costs) else sum(c for c in costs if c is not None),
        pricing_version=", ".join(sorted(versions)) or None,
        per_agent=per_agent,
    )


__all__ = ["run_analytics"]
