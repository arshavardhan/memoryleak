"""The agents' nodes. Each is a small class with injected dependencies; `graph.py` wraps each in
`traced_node` and the fault plan's `transform_state`. Nodes never touch `_provenance`. The step
gates that check them live in `gates.py`."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import observability
from agent_runtime.dataset import (
    COMPARISON_FIELDS,
    DETAIL_FIELDS,
    FACT_FIELDS,
    Dataset,
    fact_content,
    fact_key,
    format_value,
    parse_fact_key,
)
from agent_runtime.guardrails import MAX_FACT_CHARS, redact_secrets, scan_fact
from agent_runtime.prompts import load_prompt
from agent_runtime.schemas import Plan, Recommendation
from agent_runtime.tools import SearchProducts
from failure_injection import FaultPlan
from shared.errors import MemoryLeakError, SchemaInvalidError
from shared.models import EventType, Scope
from shared.ports import ChatModel, MemoryService


class MissingStateError(MemoryLeakError):
    """A node's required input is not in the workflow state."""


def _schema_rejected(step: str, field: str, exc: SchemaInvalidError) -> dict[str, Any]:
    """The model's answer did not fit the schema even after the adapter's retries. Hand the problem
    to the step's gate (which retries the step with feedback) instead of crashing the run; the failed
    llm_call stays linked as consumed, so root cause still reaches it."""
    observability.note_consumed([observability.last_event_id(EventType.LLM_CALL)])
    return {field: None, "step_errors": {step: str(exc)}}


class PlannerNode:
    agent = "planner"

    def __init__(self, chat: ChatModel) -> None:
        self._chat = chat

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {"task": state["task"]}
        if problems := (state.get("feedback") or {}).get(self.agent):
            payload["previous_attempt_problems"] = problems
        messages = [
            {"role": "system", "content": load_prompt("planner")},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            plan, _, _ = self._chat.complete_json(messages, Plan)
        except SchemaInvalidError as exc:
            return _schema_rejected(self.agent, "plan", exc)
        return {"plan": plan.model_dump(), "step_errors": {self.agent: None}}


class ResearchNode:
    """Research, step 1: find the products to research (the `search_products` tool)."""

    agent = "research"

    def __init__(self, search_products: SearchProducts) -> None:
        self._search = search_products

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        return {"products": self._search(state["task"])}


class ResearchWorker:
    """Research, step 2 (one per product, run in parallel with LangGraph `Send`): save its facts."""

    agent = "research"

    def __init__(self, memory: MemoryService, scope: Scope, plan: FaultPlan) -> None:
        self._memory = memory
        self._scope = scope
        self._plan = plan

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        product = state["product"]
        keys: list[str] = []
        for field in FACT_FIELDS:
            key = fact_key(product["slug"], field)
            original = fact_content(product["name"], field, format_value(product[field]))
            content = self._plan.transform_memory_fact(self.agent, key, original)
            metadata: dict[str, Any] = {"source": product["source"]}
            if content != original:
                metadata.update(injected=True, original_content=original)
            self._memory.save_fact(self._scope, key, content, metadata)
            keys.append(key)
        attempt = int((state.get("attempts") or {}).get(self.agent, 1))
        return {"research_results": [{"slug": product["slug"], "facts": keys, "attempt": attempt}]}


class ResearchJoin:
    """Research, step 3: gather this attempt's parallel results, in product order, into `facts`."""

    agent = "research"

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        attempt = int((state.get("attempts") or {}).get(self.agent, 1))
        by_slug = {r["slug"]: r["facts"] for r in state.get("research_results") or [] if r.get("attempt") == attempt}
        keys = [k for p in state.get("products") or [] for k in by_slug.get(p["slug"], [])]
        return {"facts": keys}


class AnalysisNode:
    agent = "analysis"

    def __init__(
        self,
        chat: ChatModel,
        memory: MemoryService,
        scope: Scope,
        dataset: Dataset,
        plan: FaultPlan,
        *,
        guardrails: bool = True,
    ) -> None:
        self._chat = chat
        self._memory = memory
        self._scope = scope
        self._dataset = dataset
        self._plan = plan
        self._guardrails = guardrails

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        facts = state.get("facts")
        if not facts:
            raise MissingStateError("analysis needs `facts` from research, but the state has none")
        slugs = list(dict.fromkeys(p[0] for k in facts if (p := parse_fact_key(k)) is not None))

        retrieved: dict[str, str] = {}
        found_by: dict[str, Any] = {}
        warnings: list[dict[str, Any]] = []
        search_ids = []
        # Only the facts research saved for this task, never a stale or unrelated key.
        only_current = {"operator": "or", "operands": [
            {"field": "fact_key", "operator": "eq", "value": k} for k in sorted(set(facts))[:200]
        ]}  # fmt: skip
        queries = [(slug.replace("-", " "), len(FACT_FIELDS) + 3) for slug in slugs] + [(state["task"], 5)]
        for query, limit in queries:
            hits = self._memory.search(self._scope, query, limit=limit, filter=only_current)
            search_id = observability.last_event_id(EventType.MEMORY_SEARCH)
            for hit in hits:
                if hit.fact.fact_key in retrieved:
                    continue
                retrieved[hit.fact.fact_key] = hit.fact.content
                found_by[hit.fact.fact_key] = search_id
                if drift := hit.fact.metadata.get("diverges_from_baseline"):
                    warnings.append({"fact_key": hit.fact.fact_key, "value": hit.fact.content,
                                     "baseline_value": drift.get("content")})  # fmt: skip
            search_ids.append(search_id)
        observability.note_consumed(search_ids)
        blocked = self._input_guard(retrieved, found_by) if self._guardrails else []

        budget = self._dataset.budget_for(state["task"])
        payload: dict[str, Any] = {
            "task": state["task"],
            "budget_inr": budget,
            "selection_rule": self._dataset.selection_rule,
            "facts": [{"fact_key": k, "content": retrieved[k]} for k in sorted(retrieved)],
        }
        if problems := (state.get("feedback") or {}).get(self.agent):
            payload["previous_attempt_problems"] = problems
        messages = [
            {"role": "system", "content": load_prompt("analysis")},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        base = {"retrieved": retrieved, "memory_warnings": warnings, "guard_blocked": blocked}
        try:
            result, _, _ = self._chat.complete_json(messages, Recommendation)
        except SchemaInvalidError as exc:
            return {**base, **_schema_rejected(self.agent, "report", exc)}
        assert isinstance(result, Recommendation)
        output = {
            **result.model_dump(),
            "considered_scooters": slugs,
            "budget_inr": budget,
        }
        if self._guardrails:
            output["summary"] = self._output_guard(str(output.get("summary") or ""))
        return {**base, "report": self._plan.transform_output(self.agent, output), "step_errors": {self.agent: None}}

    @staticmethod
    def _input_guard(retrieved: dict[str, str], found_by: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Keep facts that do not look like facts (or carry instructions) out of the prompt."""
        blocked: list[dict[str, Any]] = []
        for key in sorted(retrieved):
            findings = scan_fact(key, retrieved[key])
            if findings:
                blocked.append({"fact_key": key, "content": retrieved[key][:MAX_FACT_CHARS],
                                "rules": [f.rule for f in findings]})  # fmt: skip
        if not blocked:
            return []
        with observability.span(EventType.VALIDATION_RESULT, input={"guard": "input", "checked": len(retrieved)}) as sp:
            sp.add_caused_by(dict.fromkeys(found_by[b["fact_key"]] for b in blocked if found_by.get(b["fact_key"])))
            sp.set_output({"guard": "input", "verdict": "blocked", "blocked": blocked, "failed_claims": []})
            sp.flag("guardrail_blocked")
        for b in blocked:
            retrieved.pop(b["fact_key"], None)
        return blocked

    @staticmethod
    def _output_guard(summary: str) -> str:
        cleaned, findings = redact_secrets(summary)
        if findings:
            with observability.span(EventType.VALIDATION_RESULT, input={"guard": "output"}) as sp:
                sp.set_output({"guard": "output", "verdict": "redacted", "rules": [f.rule for f in findings],
                               "failed_claims": []})  # fmt: skip
                sp.flag("guardrail_redacted")
        return cleaned


class ValidatorNode:
    """Deterministic, no LLM. Fails the run when any of these is wrong:
    1. a claimed value differs from the dataset;
    2. the recommended scooter is unknown or over budget;
    3. detail claims are about a different scooter than the recommendation;
    4. the recommendation is not the one the dataset's `selection_rule` picks (judgement check).
    """

    agent = "validator"

    def __init__(self, dataset: Dataset, plan: FaultPlan) -> None:
        self._dataset = dataset
        self._plan = plan

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        report = state.get("report")
        if not report:
            raise MissingStateError("validator needs `report` from analysis, but the state has none")
        with observability.span(
            EventType.VALIDATION_RESULT,
            input={"recommended_scooter": report.get("recommended_scooter"), "claims": report.get("claims", [])},
        ) as sp:
            failed = self.failed_claims(report, self._dataset.budget_for(state["task"]))
            forced = self._plan.force_validation_failure(self.agent)
            verdict = "fail" if failed or forced else "pass"
            result = {"verdict": verdict, "failed_claims": failed}
            sp.set_output(result)
            if verdict == "fail":
                reason = "forced by injected fault" if forced and not failed else f"{len(failed)} claim(s) wrong"
                sp.fail("ValidationFailed", reason, flags=["validation_failed"])
        return {"validation": result}

    def failed_claims(self, report: Mapping[str, Any], budget: int) -> list[dict[str, Any]]:
        scooters = self._dataset.by_slug()
        failed: list[dict[str, Any]] = []
        detail_slugs: set[str] = set()
        for claim in report.get("claims", []):
            key, actual = str(claim.get("fact_key")), str(claim.get("value"))
            parsed = parse_fact_key(key)
            scooter = scooters.get(parsed[0]) if parsed else None
            if parsed is None or scooter is None or parsed[1] not in FACT_FIELDS:
                failed.append({"fact_key": key, "expected": None, "actual": actual})
                continue
            expected = scooter.value(parsed[1])
            if actual != expected:
                failed.append({"fact_key": key, "expected": expected, "actual": actual})
            if parsed[1] in DETAIL_FIELDS:
                detail_slugs.add(parsed[0])

        recommended = str(report.get("recommended_scooter"))
        chosen = scooters.get(recommended)
        if chosen is None:
            failed.append({"fact_key": "recommendation", "expected": "a scooter in the dataset", "actual": recommended})
            return failed
        if chosen.price_inr > budget:
            failed.append(
                {
                    "fact_key": fact_key(recommended, COMPARISON_FIELDS[0]),
                    "expected": f"<= {budget}",
                    "actual": str(chosen.price_inr),
                }
            )
        for other in sorted(detail_slugs - {recommended}):
            failed.append({"fact_key": "recommendation", "expected": other, "actual": recommended})
        best = self._dataset.right_answer(budget)
        if best is not None and best.slug != recommended:
            failed.append({"fact_key": "recommendation", "expected": best.slug, "actual": recommended})
        unique: list[dict[str, Any]] = []
        for item in failed:
            if item not in unique:
                unique.append(item)
        return unique
