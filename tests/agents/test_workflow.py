"""Workflow tests with fakes: the validated graph, its gates and retries, parallel research,
provenance links, faults, human approval and resume after a crash."""

from __future__ import annotations

from collections import Counter
from typing import Any
from uuid import UUID, uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from agent_runtime import CannotResume, RuntimeDeps, resume_check, run_workflow
from agent_runtime.fakes import PLAN, _analysis_input, demo_chat_model, faithful_analysis
from agent_runtime.llm import FakeChatModel
from causal_analysis import analyze_run
from evaluation import trace_checks
from ml_testing import FakeRunRepository, RunResult, WorkflowHarness
from shared.errors import ProviderError
from shared.models import EventStatus, EventType, FaultKind, FaultSpec, RunStatus

E = EventType
NODES = ["planner", "plan_gate", "research", "research_worker", "research_join", "research_gate",
         "analysis", "analysis_gate", "validator"]  # fmt: skip


def fault(kind: FaultKind, agent: str, **params: Any) -> FaultSpec:
    return FaultSpec(kind=kind, target_agent=agent, params=params)  # type: ignore[arg-type]


@pytest.fixture
def harness() -> WorkflowHarness:
    return WorkflowHarness()


@pytest.fixture
def healthy(harness: WorkflowHarness) -> RunResult:
    return harness.run()


def node_slice(r: RunResult, node: str) -> list[str]:
    return [e.event_type.value for e in r.events if e.node_name == node]


def gate_results(r: RunResult) -> list[tuple[str | None, Any, str]]:
    return [(e.node_name, e.metadata.get("attempt"), e.status.value) for e in r.of(E.VALIDATION_RESULT)]


def poor_judgement(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Every quoted value is true, but the pick breaks the selection rule."""
    out = faithful_analysis(messages)
    out["recommended_scooter"] = "zippa-city"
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


class Sequence_:
    """Answer with each behaviour in turn (the last one repeats); records the prompts it saw."""

    def __init__(self, *behaviours: Any) -> None:
        self.behaviours = list(behaviours)
        self.seen: list[dict[str, Any]] = []

    def __call__(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        self.seen.append(_analysis_input(messages))
        b = self.behaviours.pop(0) if len(self.behaviours) > 1 else self.behaviours[0]
        return b(messages) if callable(b) else b


# ----------------------------------------------------------------- healthy run


def test_healthy_run_passes_every_gate(healthy: RunResult) -> None:
    assert healthy.run.status is RunStatus.SUCCEEDED
    assert gate_results(healthy) == [
        ("plan_gate", 1, "succeeded"),
        ("research_gate", 1, "succeeded"),
        ("analysis_gate", 1, "succeeded"),
        ("validator", None, "succeeded"),
    ]
    final = healthy.of(E.VALIDATION_RESULT, "validator")[0].output_payload
    assert final == {"verdict": "pass", "failed_claims": []}
    assert healthy.one(E.RUN_COMPLETED).status is EventStatus.SUCCEEDED
    assert [e.sequence for e in healthy.events] == list(range(1, len(healthy.events) + 1))


def test_nodes_run_in_graph_order(healthy: RunResult) -> None:
    assert healthy.events[0].event_type is E.RUN_STARTED and healthy.events[-1].event_type is E.RUN_COMPLETED
    order = list(dict.fromkeys(e.node_name for e in healthy.events if e.node_name))
    assert order == NODES
    assert node_slice(healthy, "planner") == ["agent_started", "llm_call", "state_update", "agent_completed"]
    assert node_slice(healthy, "research") == ["agent_started", "tool_call", "state_update", "agent_completed"]
    assert Counter(node_slice(healthy, "research_worker")) == Counter(
        {"agent_started": 4, "memory_save": 20, "state_update": 4, "agent_completed": 4}
    )
    assert node_slice(healthy, "analysis") == (
        ["agent_started"] + ["memory_search"] * 5 + ["llm_call", "state_update", "agent_completed"]
    )
    for gate in ("plan_gate", "research_gate", "analysis_gate", "validator"):
        assert node_slice(healthy, gate) == ["agent_started", "validation_result", "state_update", "agent_completed"]


def test_research_fans_out_one_worker_per_scooter(healthy: RunResult) -> None:
    workers = [e for e in healthy.of(E.AGENT_STARTED) if e.node_name == "research_worker"]
    products = {w.input_payload["state"]["product"]["slug"] for w in workers}
    assert products == {"volta-x1", "zippa-city", "kaveri-e2", "ampro-lite"}
    lookup = next(e for e in healthy.of(E.AGENT_COMPLETED) if e.node_name == "research")
    assert all(w.caused_by_event_ids == [lookup.event_id] for w in workers)
    # every save belongs to exactly the worker that made it, even when workers interleave
    for w in workers:
        saves = [e for e in healthy.of(E.MEMORY_SAVE) if e.parent_event_id == w.event_id]
        slug = w.input_payload["state"]["product"]["slug"]
        assert len(saves) == 5 and all(s.input_payload["fact_key"].startswith(f"scooter:{slug}:") for s in saves)
    join = next(e for e in healthy.of(E.AGENT_STARTED) if e.node_name == "research_join")
    worker_done = {e.event_id for e in healthy.of(E.AGENT_COMPLETED) if e.node_name == "research_worker"}
    assert set(join.caused_by_event_ids) == worker_done


def test_state_updates_record_their_merge_rules(healthy: RunResult) -> None:
    worker_updates = [e for e in healthy.of(E.STATE_UPDATE) if e.node_name == "research_worker"]
    assert all(e.metadata["merge"] == {"research_results": "append"} for e in worker_updates)
    planner = next(e for e in healthy.of(E.STATE_UPDATE) if e.node_name == "planner")
    assert planner.metadata["merge"] == {"attempts": "merge", "step_errors": "merge"}
    assert planner.output_payload["attempts"] == {"planner": 1}


def test_events_carry_step_and_attempt(healthy: RunResult) -> None:
    for e in healthy.events:
        if e.node_name in ("planner", "plan_gate"):
            assert (e.metadata["step"], e.metadata["attempt"]) == ("planner", 1)
        elif e.node_name and e.node_name.startswith("research"):
            assert (e.metadata["step"], e.metadata["attempt"]) == ("research", 1)
        elif e.node_name == "validator":
            assert "step" not in e.metadata


def test_provenance_links_are_automatic(healthy: RunResult) -> None:
    done = {e.node_name: e.event_id for e in healthy.of(E.AGENT_COMPLETED)}
    started = {e.node_name: e for e in healthy.of(E.AGENT_STARTED)}
    assert started["planner"].caused_by_event_ids == []
    assert started["plan_gate"].caused_by_event_ids == [done["planner"]]
    assert started["research"].caused_by_event_ids == [done["planner"]]
    assert started["research_gate"].caused_by_event_ids == [done["research"], done["research_join"]]
    assert started["analysis"].caused_by_event_ids == [done["research_join"]]
    assert started["analysis_gate"].caused_by_event_ids == [done["analysis"]]
    assert started["validator"].caused_by_event_ids == [done["analysis"]]
    run_started = healthy.one(E.RUN_STARTED).event_id
    assert all(s.parent_event_id == run_started for s in healthy.of(E.AGENT_STARTED))


def test_spans_parent_to_their_own_node_execution(healthy: RunResult) -> None:
    starts = {e.event_id for e in healthy.of(E.AGENT_STARTED)}
    for e in healthy.events:
        if e.event_type not in (E.RUN_STARTED, E.RUN_COMPLETED, E.AGENT_STARTED):
            assert e.parent_event_id in starts, e.event_type


def test_analysis_consumed_its_searches_and_searches_consumed_saves(healthy: RunResult) -> None:
    searches = healthy.of(E.MEMORY_SEARCH)
    saves = {e.event_id for e in healthy.of(E.MEMORY_SAVE)}
    analysis_done = healthy.one(E.AGENT_COMPLETED, "analysis")
    assert analysis_done.caused_by_event_ids == [s.event_id for s in searches]
    assert all(s.caused_by_event_ids and set(s.caused_by_event_ids) <= saves for s in searches)
    assert {c for s in searches for c in s.caused_by_event_ids} == saves


def test_analysis_searches_only_this_runs_facts(healthy: RunResult) -> None:
    for s in healthy.of(E.MEMORY_SEARCH):
        operands = s.input_payload["filter"]["operands"]
        assert len(operands) == 20 and all(o["field"] == "fact_key" for o in operands)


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


def test_run_started_holds_initial_state_and_options(healthy: RunResult) -> None:
    payload = healthy.one(E.RUN_STARTED).input_payload
    assert payload is not None and payload["state"] == {"task": healthy.run.task}
    assert payload["max_attempts"] == 2 and payload["require_approval"] is False


def test_every_model_call_is_recorded_with_usage(healthy: RunResult) -> None:
    calls = healthy.of(E.LLM_CALL)
    assert [c.agent_name for c in calls] == ["planner", "analysis"]
    assert all(c.usage is not None and c.usage.total_tokens == 500 for c in calls)


# ------------------------------------------------------------------ faults


def test_memory_poison_passes_the_gate_but_fails_validation(harness: WorkflowHarness) -> None:
    harness.run()  # a healthy baseline first, so the sandbox poison shows as drift from it
    r = harness.run([fault(FaultKind.MEMORY_POISON, "research")])
    assert r.run.status is RunStatus.FAILED
    analysis_gate = r.one(E.VALIDATION_RESULT, "analysis_gate")
    assert analysis_gate.status is EventStatus.SUCCEEDED and "memory_drift" in analysis_gate.flags
    assert analysis_gate.output_payload["warnings"] == [
        {"fact_key": "scooter:volta-x1:range_km", "value": "Volta X1 range_km: 40",
         "baseline_value": "Volta X1 range_km: 115"}
    ]  # fmt: skip
    result = r.one(E.VALIDATION_RESULT, "validator")
    assert result.status is EventStatus.FAILED and "validation_failed" in result.flags
    assert {"fact_key": "scooter:volta-x1:range_km", "expected": "115", "actual": "40"} in result.output_payload[
        "failed_claims"
    ]
    poisoned = [s for s in r.of(E.MEMORY_SAVE) if s.is_injected]
    assert len(poisoned) == 1 and poisoned[0].metadata["original_value"] == "Volta X1 range_km: 115"
    assert poisoned[0].metadata["diverges_from_baseline"]["content"] == "Volta X1 range_km: 115"
    report = analyze_run(r.run, r.events, r.dependencies)
    assert report.root_cause_event_id == poisoned[0].event_id and report.confidence == "confirmed"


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


def test_corrupt_state_is_retried_then_halts_at_the_research_gate(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.CORRUPT_STATE, "research")])
    assert r.run.status is RunStatus.FAILED
    assert gate_results(r) == [
        ("plan_gate", 1, "succeeded"),
        ("research_gate", 1, "flagged"),
        ("research_gate", 2, "failed"),
    ]
    joins = [e for e in r.of(E.STATE_UPDATE) if e.node_name == "research_join"]
    assert [j.is_injected for j in joins] == [True, True] and all("facts" not in j.output_payload for j in joins)
    assert r.of(E.AGENT_STARTED, "analysis") == []  # halted before a step that would crash
    final = r.one(E.RUN_COMPLETED).output_payload["validation"]
    assert final["halted_at"] == "research_gate" and len(final["failed_claims"]) == 20
    report = analyze_run(r.run, r.events, r.dependencies)
    root = r.by_id()[report.root_cause_event_id]  # type: ignore[index]
    assert root.event_id == joins[1].event_id and root.metadata["attempt"] == 2
    assert any("research_gate rejected research attempt 1 of 2" in line for line in report.evidence)


def test_wrong_output_is_retried_then_halts_at_the_analysis_gate(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.WRONG_OUTPUT, "analysis")])
    assert r.run.status is RunStatus.FAILED
    gates = [g for g in gate_results(r) if g[0] == "analysis_gate"]
    assert gates == [("analysis_gate", 1, "flagged"), ("analysis_gate", 2, "failed")]
    failed = r.of(E.VALIDATION_RESULT, "analysis_gate")[-1].output_payload["failed_claims"]
    assert {"check": "selection_rule", "fact_key": "recommendation", "expected": "volta-x1",
            "actual": "zippa-city"} in failed  # fmt: skip
    assert r.of(E.AGENT_STARTED, "validator") == []
    report = analyze_run(r.run, r.events, r.dependencies)
    root = r.by_id()[report.root_cause_event_id]  # type: ignore[index]
    assert root.is_injected and root.node_name == "analysis" and root.metadata["attempt"] == 2


def test_validation_failure_forces_fail(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.VALIDATION_FAILURE, "validator")])
    result = r.one(E.VALIDATION_RESULT, "validator")
    assert r.run.status is RunStatus.FAILED
    assert result.is_injected and result.status is EventStatus.FAILED
    assert result.output_payload == {"verdict": "fail", "failed_claims": []}


def test_fault_targeting_another_agent_changes_nothing(harness: WorkflowHarness) -> None:
    r = harness.run([fault(FaultKind.TOOL_ERROR, "analysis")])
    assert r.run.status is RunStatus.SUCCEEDED and r.of(E.INJECTED_FAULT) == []


# --------------------------------------------------------- gates and retries


def test_a_wrong_choice_is_rejected_and_the_retry_with_feedback_recovers() -> None:
    analysis = Sequence_(poor_judgement, faithful_analysis)
    r = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": analysis})).run()
    assert r.run.status is RunStatus.SUCCEEDED
    assert [g for g in gate_results(r) if g[0] == "analysis_gate"] == [
        ("analysis_gate", 1, "flagged"),
        ("analysis_gate", 2, "succeeded"),
    ]
    assert "previous_attempt_problems" not in analysis.seen[0]
    feedback = analysis.seen[1]["previous_attempt_problems"]
    assert {"check": "selection_rule", "fact_key": "recommendation", "expected": "volta-x1",
            "actual": "zippa-city"} in feedback  # fmt: skip
    rejected = r.of(E.VALIDATION_RESULT, "analysis_gate")[0]
    assert rejected.flags == ["gate_retry"]
    assert analyze_run(r.run, r.events, r.dependencies).confidence == "none"  # a recovered slip is not a failure


def test_a_wrong_choice_every_time_halts_the_run() -> None:
    r = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": poor_judgement})).run()
    assert r.run.status is RunStatus.FAILED
    validation = r.one(E.RUN_COMPLETED).output_payload["validation"]
    assert validation["halted_at"] == "analysis_gate"
    assert {"check": "selection_rule", "fact_key": "recommendation", "expected": "volta-x1",
            "actual": "zippa-city"} in validation["failed_claims"]  # fmt: skip


@pytest.mark.parametrize(
    ("mutate", "check"),
    [
        (lambda out: out["claims"].__setitem__(0, {**out["claims"][0], "value": "999999"}), "grounding"),
        (lambda out: out["claims"].append({"fact_key": "scooter:volta-x1:weight_kg", "value": "90"}), "grounding"),
        (lambda out: out["claims"].pop(), "coverage"),
        (lambda out: out.__setitem__("recommended_scooter", "kaveri-e2"), "budget"),
    ],
)
def test_the_analysis_gate_checks_against_what_was_retrieved(mutate: Any, check: str) -> None:
    def bad(messages: list[dict[str, Any]]) -> dict[str, Any]:
        out = faithful_analysis(messages)
        mutate(out)
        return out

    r = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": bad}), max_attempts=1).run()
    assert r.run.status is RunStatus.FAILED
    problems = r.one(E.VALIDATION_RESULT, "analysis_gate").output_payload["failed_claims"]
    assert check in {p["check"] for p in problems}


def test_a_schema_error_is_retried_and_recovers() -> None:
    planner = Sequence_({"tasks": []}, PLAN)
    chat = FakeChatModel({"Plan": planner, "Recommendation": faithful_analysis})
    r = WorkflowHarness(chat=chat).run()
    assert r.run.status is RunStatus.SUCCEEDED
    calls = r.of(E.LLM_CALL, "planner")
    assert [c.status for c in calls] == [EventStatus.FAILED, EventStatus.SUCCEEDED]
    assert "schema_invalid" in calls[0].flags
    first = r.of(E.AGENT_COMPLETED, "planner")[0]
    assert first.status is EventStatus.SUCCEEDED and calls[0].event_id in first.caused_by_event_ids
    assert [g for g in gate_results(r) if g[0] == "plan_gate"] == [
        ("plan_gate", 1, "flagged"),
        ("plan_gate", 2, "succeeded"),
    ]


def test_a_persistent_schema_error_halts_and_points_at_the_model_call() -> None:
    r = WorkflowHarness(chat=FakeChatModel({}, raw={"Plan": '{"tasks": []}'})).run()
    assert r.run.status is RunStatus.FAILED
    assert r.one(E.RUN_COMPLETED).output_payload["validation"]["halted_at"] == "plan_gate"
    report = analyze_run(r.run, r.events, r.dependencies)
    root = r.by_id()[report.root_cause_event_id]  # type: ignore[index]
    assert root.event_type is E.LLM_CALL and "schema_invalid" in root.flags and root.metadata["attempt"] == 2


def test_max_attempts_one_means_no_retry() -> None:
    r = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": poor_judgement}), max_attempts=1).run()
    assert [g for g in gate_results(r) if g[0] == "analysis_gate"] == [("analysis_gate", 1, "failed")]


# --------------------------------------------------------- approval and resume


def test_approval_pauses_then_approve_completes() -> None:
    h = WorkflowHarness(checkpointer=InMemorySaver())
    paused = h.run(require_approval=True)
    assert paused.run.status is RunStatus.RUNNING and paused.run.awaiting_approval
    assert paused.of(E.RUN_COMPLETED) == [] and paused.of(E.AGENT_STARTED, "validator") == []
    waiting = paused.one(E.AGENT_COMPLETED, "approval")
    assert waiting.status is EventStatus.FLAGGED and waiting.flags == ["awaiting_approval"]
    assert resume_check(paused.run.run_id, h.deps())[0] == "approval"

    done = h.resume(paused.run.run_id, {"decision": "approve", "note": "looks right"})
    assert done.run.status is RunStatus.SUCCEEDED and not done.run.awaiting_approval
    resumed = [e for e in done.of(E.STATE_UPDATE) if e.metadata.get("resumed")]
    assert len(resumed) == 1 and resumed[0].metadata == {"resumed": "approval", "decision": "approve"}
    assert done.one(E.RUN_STARTED).event_id == paused.one(E.RUN_STARTED).event_id
    assert all(e.trace_id == done.events[0].trace_id for e in done.events)
    assert [e.sequence for e in done.events] == list(range(1, len(done.events) + 1))
    human = next(e for e in done.of(E.VALIDATION_RESULT) if (e.input_payload or {}).get("gate") == "human_approval")
    assert human.output_payload["note"] == "looks right" and human.status is EventStatus.SUCCEEDED


def test_approval_reject_fails_the_run_with_the_reviewers_note() -> None:
    h = WorkflowHarness(checkpointer=InMemorySaver())
    paused = h.run(require_approval=True)
    done = h.resume(paused.run.run_id, {"decision": "reject", "note": "too slow to charge"})
    assert done.run.status is RunStatus.FAILED and done.of(E.AGENT_STARTED, "validator") == []
    report = analyze_run(done.run, done.events, done.dependencies)
    root = done.by_id()[report.root_cause_event_id]  # type: ignore[index]
    assert "rejected_by_reviewer" in root.flags and root.error_message == "too slow to charge"


def test_a_crashed_run_resumes_from_its_last_checkpoint() -> None:
    calls = {"n": 0}

    def flaky(messages: list[dict[str, Any]]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProviderError("model server went away")
        return faithful_analysis(messages)

    h = WorkflowHarness(chat=FakeChatModel({"Plan": PLAN, "Recommendation": flaky}), checkpointer=InMemorySaver())
    crashed = h.run()
    assert crashed.run.status is RunStatus.FAILED and crashed.one(E.ERROR).error_type == "ProviderError"
    kind, pending = resume_check(crashed.run.run_id, h.deps())
    assert (kind, pending) == ("crash", ["analysis"])

    done = h.resume(crashed.run.run_id)
    assert done.run.status is RunStatus.SUCCEEDED
    # research ran once: the resume continued from the checkpoint after it
    assert len([e for e in done.of(E.AGENT_STARTED) if e.node_name == "research"]) == 1
    assert len(done.of(E.RUN_COMPLETED)) == 2
    assert analyze_run(done.run, done.events, done.dependencies).confidence == "none"
    assert trace_checks(done.events, done.dependencies)[3] == []  # the resumed trace is complete
    with pytest.raises(CannotResume, match="already succeeded"):
        resume_check(crashed.run.run_id, h.deps())


def test_a_run_that_crashed_at_the_first_step_resumes_with_a_complete_trace() -> None:
    calls = {"n": 0}

    def down_once(messages: list[dict[str, Any]]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProviderError("connection error")
        return PLAN

    h = WorkflowHarness(chat=FakeChatModel({"Plan": down_once, "Recommendation": faithful_analysis}),
                        checkpointer=InMemorySaver())  # fmt: skip
    crashed = h.run()
    assert resume_check(crashed.run.run_id, h.deps()) == ("crash", ["planner"])
    done = h.resume(crashed.run.run_id)
    assert done.run.status is RunStatus.SUCCEEDED
    assert trace_checks(done.events, done.dependencies)[3] == []


def test_resume_needs_a_checkpointer_and_something_to_resume(harness: WorkflowHarness) -> None:
    r = harness.run()
    with pytest.raises(CannotResume, match="checkpointer"):
        resume_check(r.run.run_id, harness.deps())
    h = WorkflowHarness(checkpointer=InMemorySaver())
    failed = h.run([fault(FaultKind.VALIDATION_FAILURE, "validator")])
    with pytest.raises(CannotResume, match="no step left"):
        resume_check(failed.run.run_id, h.deps())


# --------------------------------------------------------- failure handling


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
