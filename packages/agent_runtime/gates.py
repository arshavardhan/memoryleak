"""Step validation gates: deterministic checks that run after each step, before its output is used.

A gate sees only what the step had (its inputs and what it retrieved), never the dataset's ground
truth: that stays the final Validator's job. Each check returns *problems* in the validator's
shape, `{"check", "fact_key", "expected", "actual"}`, so a rejection reads the same everywhere.

Verdicts: "pass" → next step; "retry" → back to the step with the problems as feedback;
"fail" → attempts exhausted, the run halts with a failed validation.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import observability
from agent_runtime.dataset import COMPARISON_FIELDS, DETAIL_FIELDS, FACT_FIELDS, fact_key, fact_value, parse_fact_key
from shared.models import EventType

Problem = dict[str, Any]
NON_RETRYABLE = frozenset({"guardrail"})  # asking the model again cannot fix the step's input


def _problem(check: str, key: str, expected: Any, actual: Any) -> Problem:
    return {"check": check, "fact_key": key, "expected": expected, "actual": actual}


# ----------------------------------------------------------------- the checks (pure)


def check_plan(plan: Mapping[str, Any] | None, error: str | None) -> list[Problem]:
    if not plan:
        return [_problem("schema", "plan", "a plan with 3 tasks", error or "no plan")]
    tasks = [str(t).strip() for t in plan.get("tasks") or []]
    problems: list[Problem] = []
    if len(tasks) != 3:
        problems.append(_problem("shape", "plan.tasks", 3, len(tasks)))
    if any(not t for t in tasks):
        problems.append(_problem("shape", "plan.tasks", "non-empty tasks", "an empty task"))
    if len(set(tasks)) != len(tasks):
        problems.append(_problem("shape", "plan.tasks", "distinct tasks", "duplicate tasks"))
    if any(len(t) > 300 for t in tasks):
        problems.append(_problem("shape", "plan.tasks", "tasks of at most 300 characters", "a longer task"))
    return problems


def check_research(products: list[Mapping[str, Any]] | None, facts: list[str] | None) -> list[Problem]:
    if not products:
        return [_problem("coverage", "products", "at least one product found", "none")]
    expected = [fact_key(str(p["slug"]), f) for p in products for f in FACT_FIELDS]
    saved = set(facts or [])
    return [_problem("coverage", k, "saved", "missing") for k in expected if k not in saved]


def values_by_scooter(retrieved: Mapping[str, str]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for key, content in retrieved.items():
        parsed = parse_fact_key(key)
        if parsed:
            out.setdefault(parsed[0], {})[parsed[1]] = fact_value(content)
    return out


def _number(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def best_by_rule(values: Mapping[str, Mapping[str, str]], budget: int) -> str | None:
    """The dataset's selection rule applied to *retrieved* values: within budget, longest range,
    then most service centres. None when nothing retrieved is within budget."""
    within = [s for s, f in values.items() if (price := _number(f.get("price_inr"))) is not None and price <= budget]
    if not within:
        return None
    return max(
        sorted(within),
        key=lambda s: (
            _number(values[s].get("range_km")) or 0,
            _number(values[s].get("service_centres_bengaluru")) or 0,
        ),
    )


def check_report(
    report: Mapping[str, Any] | None, retrieved: Mapping[str, str], budget: int, error: str | None
) -> list[Problem]:
    if not report:
        return [_problem("schema", "report", "a valid recommendation", error or "no report")]
    problems: list[Problem] = []
    claims = [c for c in report.get("claims") or [] if isinstance(c, Mapping)]
    claimed: dict[str, str] = {}
    for c in claims:
        key, value = str(c.get("fact_key")), str(c.get("value"))
        claimed[key] = value
        if key not in retrieved:
            problems.append(_problem("grounding", key, "a retrieved fact", "not retrieved"))
        elif value != fact_value(retrieved[key]):
            problems.append(_problem("grounding", key, fact_value(retrieved[key]), value))

    values = values_by_scooter(retrieved)
    recommended = str(report.get("recommended_scooter"))
    if recommended not in values:
        problems.append(_problem("decision", "recommendation", "a scooter among the retrieved facts", recommended))
        return problems
    price = _number(values[recommended].get("price_inr"))
    if price is not None and price > budget:
        problems.append(
            _problem("budget", fact_key(recommended, "price_inr"), f"<= {budget}", values[recommended]["price_inr"])
        )
    best = best_by_rule(values, budget)
    if best is not None and best != recommended:
        problems.append(_problem("selection_rule", "recommendation", best, recommended))

    required = [fact_key(s, f) for s in values for f in COMPARISON_FIELDS if f in values[s]]
    required += [fact_key(recommended, f) for f in DETAIL_FIELDS if f in values[recommended]]
    problems += [_problem("coverage", k, "claimed", "missing") for k in required if k not in claimed]
    for key in claimed:
        parsed = parse_fact_key(key)
        if parsed and parsed[1] in DETAIL_FIELDS and parsed[0] != recommended:
            problems.append(_problem("consistency", key, f"a detail of {recommended}", f"a detail of {parsed[0]}"))
    return problems


# ----------------------------------------------------------------- the gate node


class Gate:
    """One LangGraph node per gated step. Records a `validation_result` span:
    pass → succeeded · retry → flagged `gate_retry` · fail → failed `validation_failed`."""

    def __init__(self, step: str, max_attempts: int, *, name: str | None = None) -> None:
        self.step = step
        self.name = name or f"{step}_gate"
        self.max_attempts = max_attempts

    def problems(self, state: Mapping[str, Any]) -> list[Problem]:  # pragma: no cover - overridden
        raise NotImplementedError

    def warnings(self, state: Mapping[str, Any]) -> list[dict[str, Any]]:
        return []

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        attempt = int((state.get("attempts") or {}).get(self.step, 1))
        problems = self.problems(state)
        warnings = self.warnings(state)
        retryable = not any(p.get("check") in NON_RETRYABLE for p in problems)
        verdict = "pass" if not problems else "retry" if retryable and attempt < self.max_attempts else "fail"
        result = {
            "gate": self.name,
            "step": self.step,
            "attempt": attempt,
            "max_attempts": self.max_attempts,
            "verdict": verdict,
            "failed_claims": problems,
            "warnings": warnings,
        }
        with observability.span(EventType.VALIDATION_RESULT, input={"gate": self.name, "attempt": attempt}) as sp:
            sp.set_output(result)
            if warnings:
                sp.add_flag("memory_drift")
            if verdict == "retry":
                sp.flag("gate_retry")
            elif verdict == "fail":
                sp.fail("ValidationFailed", f"{self.name}: {len(problems)} problem(s) after {attempt} attempt(s)",
                        flags=["validation_failed"])  # fmt: skip
        update: dict[str, Any] = {"gates": {self.step: result}}
        if verdict == "retry":
            update["feedback"] = {self.step: problems}
        elif verdict == "fail":
            update["validation"] = {"verdict": "fail", "failed_claims": problems, "halted_at": self.name}
        return update


class PlanGate(Gate):
    def problems(self, state: Mapping[str, Any]) -> list[Problem]:
        return check_plan(state.get("plan"), (state.get("step_errors") or {}).get(self.step))


class ResearchGate(Gate):
    def problems(self, state: Mapping[str, Any]) -> list[Problem]:
        return check_research(state.get("products"), state.get("facts"))


class AnalysisGate(Gate):
    def __init__(self, step: str, max_attempts: int, budget_for: Any) -> None:
        super().__init__(step, max_attempts)
        self._budget_for = budget_for

    def problems(self, state: Mapping[str, Any]) -> list[Problem]:
        blocked = [
            _problem("guardrail", str(b.get("fact_key")), "a plain fact", ", ".join(b.get("rules") or []))
            for b in state.get("guard_blocked") or []
        ]
        return blocked + check_report(
            state.get("report"),
            state.get("retrieved") or {},
            self._budget_for(state["task"]),
            (state.get("step_errors") or {}).get(self.step),
        )

    def warnings(self, state: Mapping[str, Any]) -> list[dict[str, Any]]:
        return list(state.get("memory_warnings") or [])
