"""The four agents. Each is a small class with injected dependencies; `graph.py` wraps each
in `traced_node` and the fault plan's `transform_state`. Nodes never touch `_provenance`."""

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
    fact_value,
    format_value,
    parse_fact_key,
)
from agent_runtime.prompts import load_prompt
from agent_runtime.schemas import Plan, Recommendation
from agent_runtime.tools import SearchProducts
from failure_injection import FaultPlan
from shared.errors import MemoryLeakError, SchemaInvalidError
from shared.models import EventType, Scope
from shared.ports import ChatModel, MemoryService


class MissingStateError(MemoryLeakError):
    """A node's required input is not in the workflow state."""


class PlannerNode:
    agent = "planner"

    def __init__(self, chat: ChatModel) -> None:
        self._chat = chat

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": load_prompt("planner")},
            {"role": "user", "content": json.dumps({"task": state["task"]}, ensure_ascii=False)},
        ]
        plan, _, _ = self._chat.complete_json(messages, Plan)
        return {"plan": plan.model_dump()}


class ResearchNode:
    agent = "research"

    def __init__(self, memory: MemoryService, scope: Scope, search_products: SearchProducts, plan: FaultPlan) -> None:
        self._memory = memory
        self._scope = scope
        self._search = search_products
        self._plan = plan

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        products = self._search(state["task"])
        keys: list[str] = []
        for product in products:
            for field in FACT_FIELDS:
                key = fact_key(product["slug"], field)
                original = fact_content(product["name"], field, format_value(product[field]))
                content = self._plan.transform_memory_fact(self.agent, key, original)
                metadata: dict[str, Any] = {"source": product["source"]}
                if content != original:
                    metadata.update(injected=True, original_content=original)
                self._memory.save_fact(self._scope, key, content, metadata)
                keys.append(key)
        return {"facts": keys}


class AnalysisNode:
    agent = "analysis"

    def __init__(self, chat: ChatModel, memory: MemoryService, scope: Scope, dataset: Dataset, plan: FaultPlan) -> None:
        self._chat = chat
        self._memory = memory
        self._scope = scope
        self._dataset = dataset
        self._plan = plan

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        facts = state.get("facts")
        if not facts:
            raise MissingStateError("analysis needs `facts` from research, but the state has none")
        slugs = list(dict.fromkeys(p[0] for k in facts if (p := parse_fact_key(k)) is not None))

        retrieved: dict[str, str] = {}
        search_ids = []
        queries = [(slug.replace("-", " "), len(FACT_FIELDS) + 3) for slug in slugs] + [(state["task"], 5)]
        for query, limit in queries:
            for hit in self._memory.search(self._scope, query, limit=limit):
                retrieved.setdefault(hit.fact.fact_key, hit.fact.content)
            search_ids.append(observability.last_event_id(EventType.MEMORY_SEARCH))
        observability.note_consumed(search_ids)

        budget = self._dataset.budget_for(state["task"])
        messages = [
            {"role": "system", "content": load_prompt("analysis")},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "task": state["task"],
                        "budget_inr": budget,
                        "selection_rule": self._dataset.selection_rule,
                        "facts": [{"fact_key": k, "content": retrieved[k]} for k in sorted(retrieved)],
                    },
                    ensure_ascii=False,
                ),
            },
        ]
        result, _, _ = self._chat.complete_json(messages, Recommendation)
        assert isinstance(result, Recommendation)
        self._check_claims_are_grounded(result, retrieved)
        output = {
            **result.model_dump(),
            "considered_scooters": slugs,
            "budget_inr": budget,
        }
        return {"report": self._plan.transform_output(self.agent, output)}

    @staticmethod
    def _check_claims_are_grounded(rec: Recommendation, retrieved: Mapping[str, str]) -> None:
        problems = []
        for claim in rec.claims:
            if claim.fact_key not in retrieved:
                problems.append(f"{claim.fact_key}: not among the retrieved facts")
            elif claim.value != fact_value(retrieved[claim.fact_key]):
                problems.append(
                    f"{claim.fact_key}: value {claim.value!r} is not copied from {retrieved[claim.fact_key]!r}"
                )
        if problems:
            raise SchemaInvalidError("ungrounded claims: " + "; ".join(problems))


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
