"""Workflow tests with fakes: event order, automatic provenance links, faults, failure handling."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest

from agent_runtime import RuntimeDeps, run_workflow
from agent_runtime.fakes import PLAN, _analysis_input, demo_chat_model, faithful_analysis
from agent_runtime.llm import FakeChatModel
from ml_testing import FakeRunRepository, RunResult, WorkflowHarness
from shared.models import EventStatus, EventType, FaultKind, FaultSpec, RunStatus

E = EventType


def fault(kind: FaultKind, agent: str, **params: Any) -> FaultSpec:
    return FaultSpec(kind=kind, target_agent=agent, params=params)  # type: ignore[arg-type]


@pytest.fixture
def harness() -> WorkflowHarness:
    return WorkflowHarness()


@pytest.fixture
def healthy(harness: WorkflowHarness) -> RunResult:
    return harness.run()


def agent_slice(r: RunResult, agent: str) -> list[str]:
    return [e.event_type.value for e in r.events if e.agent_name == agent]


# ----------------------------------------------------------------- healthy run


def test_healthy_run_passes(healthy: RunResult) -> None:
    assert healthy.run.status is RunStatus.SUCCEEDED
    assert healthy.one(E.VALIDATION_RESULT).output_payload == {"verdict": "pass", "failed_claims": []}
    assert healthy.one(E.RUN_COMPLETED).status is EventStatus.SUCCEEDED
    assert [e.sequence for e in healthy.events] == list(range(1, len(healthy.events) + 1))


def test_event_order_per_node(healthy: RunResult) -> None:
    assert healthy.events[0].event_type is E.RUN_STARTED and healthy.events[-1].event_type is E.RUN_COMPLETED
    assert agent_slice(healthy, "planner") == ["agent_started", "llm_call", "state_update", "agent_completed"]
    assert agent_slice(healthy, "research") == (
        ["agent_started", "tool_call"] + ["memory_save"] * 20 + ["state_update", "agent_completed"]
    )
    assert agent_slice(healthy, "analysis") == (
        ["agent_started"] + ["memory_search"] * 5 + ["llm_call", "state_update", "agent_completed"]
    )
    assert agent_slice(healthy, "validator") == [
        "agent_started",
        "validation_result",
        "state_update",
        "agent_completed",
    ]
    agents_in_order = list(dict.fromkeys(e.agent_name for e in healthy.events if e.agent_name))
    assert agents_in_order == ["planner", "research", "analysis", "validator"]


def test_provenance_links_are_automatic(healthy: RunResult) -> None:
    completed = {e.agent_name: e.event_id for e in healthy.of(E.AGENT_COMPLETED)}
    started = {e.agent_name: e for e in healthy.of(E.AGENT_STARTED)}
    assert started["planner"].caused_by_event_ids == []
    assert started["research"].caused_by_event_ids == [completed["planner"]]
    assert started["analysis"].caused_by_event_ids == [completed["research"]]
    assert started["validator"].caused_by_event_ids == [completed["analysis"]]
    run_started = healthy.one(E.RUN_STARTED).event_id
    assert all(s.parent_event_id == run_started for s in started.values())


def test_spans_parent_to_their_agent(healthy: RunResult) -> None:
    started = {e.agent_name: e.event_id for e in healthy.of(E.AGENT_STARTED)}
    for e in healthy.events:
        if e.event_type in {
            E.LLM_CALL,
            E.TOOL_CALL,
            E.MEMORY_SAVE,
            E.MEMORY_SEARCH,
            E.VALIDATION_RESULT,
            E.STATE_UPDATE,
            E.AGENT_COMPLETED,
        }:
            assert e.parent_event_id == started[e.agent_name], e.event_type


def test_analysis_consumed_its_searches_and_searches_consumed_saves(healthy: RunResult) -> None:
    searches = healthy.of(E.MEMORY_SEARCH)
    saves = {e.event_id for e in healthy.of(E.MEMORY_SAVE)}
    analysis_done = healthy.one(E.AGENT_COMPLETED, "analysis")
    assert analysis_done.caused_by_event_ids == [s.event_id for s in searches]
    assert all(s.caused_by_event_ids and set(s.caused_by_event_ids) <= saves for s in searches)
    covered = {c for s in searches for c in s.caused_by_event_ids}
    assert covered == saves  # every saved fact was retrieved by some search


def test_dependencies_mirror_event_links(healthy: RunResult) -> None:
    kinds = {(d.event_id, d.depends_on_event_id, d.kind) for d in healthy.dependencies}
    for e in healthy.events:
        if e.parent_event_id:
            assert (e.event_id, e.parent_event_id, "parent") in kinds
        for c in e.caused_by_event_ids:
            assert (e.event_id, c, "consumed") in kinds


def test_normal_run_uses_baseline_scope_and_sandbox_its_own(harness: WorkflowHarness) -> None:
    normal = harness.run()
    sandbox = harness.run(sandbox=True)
    scope_of = lambda r: r.of(E.MEMORY_SAVE)[0].input_payload["scope"]  # noqa: E731
    assert scope_of(normal) == {"project_id": "demo", "user_id": "baseline"}
    assert scope_of(sandbox) == {"project_id": "demo", "user_id": f"sandbox-{sandbox.run.run_id}"}


def test_run_started_holds_initial_state(healthy: RunResult) -> None:
    payload = healthy.one(E.RUN_STARTED).input_payload
    assert payload is not None and payload["state"] == {"task": healthy.run.task}


def test_every_model_call_is_recorded_with_usage(healthy: RunResult) -> None:
    calls = healthy.of(E.LLM_CALL)
    assert [c.agent_name for c in calls] == ["planner", "analysis"]
    assert all(c.usage is not None and c.usage.total_tokens == 500 for c in calls)


# ------------------------------------------------------------------ faults


def test_memory_poison_fails_validation_naming_the_fact(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.MEMORY_POISON, "research")])
    assert r.run.status is RunStatus.FAILED
    result = r.one(E.VALIDATION_RESULT)
    assert result.status is EventStatus.FAILED and "validation_failed" in result.flags
    assert {"fact_key": "scooter:volta-x1:range_km", "expected": "115", "actual": "40"} in result.output_payload[
        "failed_claims"
    ]
    poisoned = [s for s in r.of(E.MEMORY_SAVE) if s.is_injected]
    assert len(poisoned) == 1 and poisoned[0].input_payload["fact_key"] == "scooter:volta-x1:range_km"
    assert poisoned[0].metadata["original_value"] == "Volta X1 range_km: 115"
    fault_event = r.one(E.INJECTED_FAULT)
    assert fault_event.sequence < poisoned[0].sequence and not fault_event.is_injected


def test_tool_error_fails_research_and_records_error(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.TOOL_ERROR, "research")])
    assert r.run.status is RunStatus.FAILED
    call = r.one(E.TOOL_CALL)
    assert call.status is EventStatus.FAILED and {"tool_exception", "injected"} <= set(call.flags)
    done = r.one(E.AGENT_COMPLETED, "research")
    assert done.status is EventStatus.FAILED
    error = r.one(E.ERROR)
    assert error.caused_by_event_ids == [done.event_id] and error.error_type == "InjectedToolError"
    assert r.of(E.AGENT_STARTED, "analysis") == []
    assert r.one(E.RUN_COMPLETED).status is EventStatus.FAILED


def test_corrupt_state_removes_facts_and_keeps_the_link(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.CORRUPT_STATE, "research")])
    assert r.run.status is RunStatus.FAILED
    update = r.one(E.STATE_UPDATE, "research")
    assert update.is_injected and update.output_payload == {}
    analysis_started = r.one(E.AGENT_STARTED, "analysis")
    assert analysis_started.caused_by_event_ids == [r.one(E.AGENT_COMPLETED, "research").event_id]
    assert r.one(E.AGENT_COMPLETED, "analysis").error_type == "MissingStateError"


def test_wrong_output_swaps_recommendation_and_validator_catches_it(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.WRONG_OUTPUT, "analysis")])
    assert r.run.status is RunStatus.FAILED
    update = r.one(E.STATE_UPDATE, "analysis")
    assert update.is_injected and update.output_payload["report"]["recommended_scooter"] == "zippa-city"
    assert r.one(E.VALIDATION_RESULT).output_payload["failed_claims"] == [
        {"fact_key": "recommendation", "expected": "volta-x1", "actual": "zippa-city"}
    ]


def test_validation_failure_forces_fail(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.VALIDATION_FAILURE, "validator")])
    result = r.one(E.VALIDATION_RESULT)
    assert r.run.status is RunStatus.FAILED
    assert result.is_injected and result.status is EventStatus.FAILED
    assert result.output_payload == {"verdict": "fail", "failed_claims": []}


def test_fault_targeting_another_agent_changes_nothing(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.TOOL_ERROR, "analysis")])
    assert r.run.status is RunStatus.SUCCEEDED and r.of(E.INJECTED_FAULT) == []


# --------------------------------------------------------- failure handling


def test_ungrounded_claim_is_schema_invalid() -> None:
    def lying(messages: list[dict[str, Any]]) -> dict[str, Any]:
        out = faithful_analysis(messages)
        out["claims"][0] = {**out["claims"][0], "value": "999999"}
        return out

    r = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": lying})).run()
    done = r.one(E.AGENT_COMPLETED, "analysis")
    assert done.status is EventStatus.FAILED and "schema_invalid" in done.flags
    assert "not copied from" in (done.error_message or "")
    assert r.run.status is RunStatus.FAILED


def test_claim_about_unretrieved_fact_is_schema_invalid() -> None:
    def invents(messages: list[dict[str, Any]]) -> dict[str, Any]:
        out = faithful_analysis(messages)
        out["claims"].append({"fact_key": "scooter:volta-x1:weight_kg", "value": "90"})
        return out

    r = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": invents})).run()
    assert "not among the retrieved facts" in (r.one(E.AGENT_COMPLETED, "analysis").error_message or "")


def test_model_schema_error_fails_the_node() -> None:
    r = WorkflowHarness(chat=FakeChatModel({}, raw={"Plan": '{"tasks": []}'})).run()
    call = r.one(E.LLM_CALL, "planner")
    assert "schema_invalid" in call.flags and call.status is EventStatus.FAILED
    assert r.one(E.AGENT_COMPLETED, "planner").status is EventStatus.FAILED
    assert r.run.status is RunStatus.FAILED


def test_invalid_fault_params_become_a_recorded_error(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.MEMORY_POISON, "research", value="lots")])
    assert r.run.status is RunStatus.FAILED
    assert r.one(E.ERROR).error_type == "UnknownFaultError"
    assert [e.event_type for e in r.events] == [E.RUN_STARTED, E.ERROR, E.RUN_COMPLETED]


def test_missing_run_never_raises() -> None:
    runs = FakeRunRepository()
    run_workflow(uuid4(), RuntimeDeps(runs, demo_chat_model(), WorkflowHarness().memory))


def test_repository_failure_never_raises() -> None:
    class Broken(FakeRunRepository):
        def get(self, run_id: UUID) -> Any:
            raise RuntimeError("db down")

    run_workflow(uuid4(), RuntimeDeps(Broken(), demo_chat_model(), WorkflowHarness().memory))


def test_correct_facts_but_wrong_choice_now_fails_the_judgement_check() -> None:
    """Every quoted value is true, but the pick breaks the selection rule: the run must fail."""

    def poor_judgement(messages: list[dict[str, Any]]) -> dict[str, Any]:
        out = faithful_analysis(messages)
        out["recommended_scooter"] = "zippa-city"  # within budget, shorter range
        out["claims"] = [
            c
            for c in out["claims"]
            if not c["fact_key"].startswith("scooter:volta-x1:") or c["fact_key"].endswith(("price_inr", "range_km"))
        ]
        facts = {f["fact_key"]: f["content"] for f in _analysis_input(messages)["facts"]}
        out["claims"] += [
            {"fact_key": f"scooter:zippa-city:{f}", "value": facts[f"scooter:zippa-city:{f}"].rpartition(": ")[2]}
            for f in ("top_speed_kmph", "charging_hours", "service_centres_bengaluru")
        ]
        return out

    r = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": poor_judgement})).run()
    result = r.one(E.VALIDATION_RESULT)
    assert r.run.status is RunStatus.FAILED
    assert result.output_payload["failed_claims"] == [
        {"fact_key": "recommendation", "expected": "volta-x1", "actual": "zippa-city"}
    ]
