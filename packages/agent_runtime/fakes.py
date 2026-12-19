"""Deterministic stand-ins for unit tests and fixture generation. Never used for real runs.

`demo_chat_model()` behaves like a faithful model: the Analysis response copies every claim
value from the facts it was given, so a poisoned fact flows through exactly as recorded.
"""

from __future__ import annotations

import json
from typing import Any

from agent_runtime.dataset import COMPARISON_FIELDS, DETAIL_FIELDS, fact_value, load_dataset, parse_fact_key
from agent_runtime.llm import FakeChatModel
from shared.models import Usage

PLAN = {
    "tasks": [
        "Look up price and real-world range for each scooter",
        "Check charging time and top speed",
        "Check service centre coverage in Bengaluru",
    ]
}


def _analysis_input(messages: list[dict[str, Any]]) -> dict[str, Any]:
    for m in reversed(messages):
        if m["role"] == "user":
            data: dict[str, Any] = json.loads(m["content"])
            return data
    raise ValueError("no user message")


def faithful_analysis(messages: list[dict[str, Any]]) -> dict[str, Any]:
    data = _analysis_input(messages)
    facts = {f["fact_key"]: f["content"] for f in data["facts"]}
    budget = int(data["budget_inr"])
    by_slug: dict[str, dict[str, str]] = {}
    for key, content in facts.items():
        parsed = parse_fact_key(key)
        if parsed:
            by_slug.setdefault(parsed[0], {})[parsed[1]] = fact_value(content)
    within = [s for s, f in by_slug.items() if "price_inr" in f and float(f["price_inr"]) <= budget]
    best = max(
        within,
        key=lambda s: (float(by_slug[s].get("range_km", "0")), float(by_slug[s].get("service_centres_bengaluru", "0"))),
    )
    claims = [
        {"fact_key": f"scooter:{slug}:{field}", "value": fields[field]}
        for slug, fields in sorted(by_slug.items())
        for field in COMPARISON_FIELDS
        if field in fields
    ] + [
        {"fact_key": f"scooter:{best}:{field}", "value": by_slug[best][field]}
        for field in DETAIL_FIELDS
        if field in by_slug[best]
    ]
    name = next(s.name for s in load_dataset().scooters if s.slug == best)
    return {
        "recommended_scooter": best,
        "summary": f"{name} has the longest range among the scooters within the budget.",
        "claims": claims,
    }


DEMO_USAGE = Usage(input_tokens=420, output_tokens=80, total_tokens=500)


def demo_chat_model(usage: Usage | None = DEMO_USAGE) -> FakeChatModel:
    return FakeChatModel({"Plan": PLAN, "Recommendation": faithful_analysis}, usage=usage)
