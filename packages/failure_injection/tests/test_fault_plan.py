from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from failure_injection import FaultKind, FaultPlan, FaultSpec, InjectedToolError, UnknownFaultError, registered_kinds
from failure_injection.handlers import FaultHandler, handler_for
from ml_testing import in_agent, traced_run
from shared.models import EventType

POISON_DEFAULTS = {FaultKind.MEMORY_POISON: {"fact_key": "scooter:volta-x1:range_km"}}


def plan(*specs: FaultSpec) -> FaultPlan:
    return FaultPlan.from_specs(specs, defaults=POISON_DEFAULTS)


def test_every_kind_has_a_registered_handler() -> None:
    assert registered_kinds() == frozenset(FaultKind)


def test_unknown_kind_is_rejected_by_validation() -> None:
    with pytest.raises(ValidationError):
        FaultSpec.model_validate({"kind": "melt_cpu", "target_agent": "research"})
    with pytest.raises(ValidationError):
        FaultSpec.model_validate({"kind": "tool_error", "target_agent": "nobody"})


def test_kind_without_handler_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    from failure_injection import handlers

    monkeypatch.delitem(handlers._REGISTRY, FaultKind.TOOL_ERROR)
    with pytest.raises(UnknownFaultError):
        handler_for(FaultSpec(kind=FaultKind.TOOL_ERROR, target_agent="research"))


def test_empty_plan_changes_nothing_and_records_nothing() -> None:
    empty = FaultPlan.from_specs([])
    output = {"recommended_scooter": "volta-x1", "considered_scooters": ["volta-x1", "zippa-city"]}
    update = {"facts": ["a"]}
    with traced_run() as run:
        before = len(run.events())

        def body() -> dict[str, Any]:
            empty.before_tool("research", "search_products")
            assert empty.transform_output("analysis", output) == output
            assert empty.transform_state("research", update) == update
            assert empty.transform_memory_fact("research", "k", "Volta X1 range_km: 115") == "Volta X1 range_km: 115"
            assert empty.force_validation_failure("validator") is False
            return {}

        in_agent("research", body)
        assert empty.is_empty
        recorded = run.events()[before:]
        assert [e.event_type for e in recorded] == [
            EventType.AGENT_STARTED,
            EventType.STATE_UPDATE,
            EventType.AGENT_COMPLETED,
        ]
        assert not any(e.is_injected for e in recorded)


def test_hooks_ignore_other_agents() -> None:
    p = plan(FaultSpec(kind=FaultKind.CORRUPT_STATE, target_agent="research"))
    with traced_run() as run:
        assert p.transform_state("analysis", {"facts": [1]}) == {"facts": [1]}
        assert run.events(EventType.INJECTED_FAULT) == []


def test_wrong_output_swaps_recommendation_and_marks_agent_output() -> None:
    p = plan(FaultSpec(kind=FaultKind.WRONG_OUTPUT, target_agent="analysis"))
    output = {"recommended_scooter": "volta-x1", "considered_scooters": ["volta-x1", "zippa-city"]}
    with traced_run() as run:
        result: dict[str, Any] = {}
        in_agent("analysis", lambda: result.update(p.transform_output("analysis", output)) or {"report": result})
        assert result["recommended_scooter"] == "zippa-city"
        (fault,) = run.events(EventType.INJECTED_FAULT)
        assert fault.output_payload == {
            "kind": "wrong_output",
            "target_agent": "analysis",
            "original_value": "volta-x1",
            "injected_value": "zippa-city",
            "field": "recommended_scooter",
        }
        (update,) = run.events(EventType.STATE_UPDATE)
        assert update.is_injected and "injected" in update.flags
        assert update.metadata["original_value"] == "volta-x1"
        assert update.metadata["injected_value"] == "zippa-city"
        (completed,) = run.events(EventType.AGENT_COMPLETED)
        assert completed.is_injected


def test_wrong_output_honours_explicit_value() -> None:
    p = plan(FaultSpec(kind=FaultKind.WRONG_OUTPUT, target_agent="analysis", params={"value": "kaveri-e2"}))
    with traced_run():
        out = p.transform_output("analysis", {"recommended_scooter": "volta-x1"})
    assert out["recommended_scooter"] == "kaveri-e2"


def test_tool_error_raises_inside_the_tool_span_and_marks_it() -> None:
    import observability

    p = plan(FaultSpec(kind=FaultKind.TOOL_ERROR, target_agent="research"))

    @observability.traced_tool("search_products")
    def tool() -> list[str]:
        p.before_tool("research", "search_products")
        return ["never"]

    with traced_run() as run:
        with pytest.raises(InjectedToolError, match="simulated tool failure"):
            in_agent("research", lambda: {"facts": tool()})
        (call,) = run.events(EventType.TOOL_CALL)
        assert call.status.value == "failed"
        assert {"tool_exception", "injected"} <= set(call.flags)
        assert call.metadata["injected_value"] == "simulated tool failure"
        assert len(run.events(EventType.INJECTED_FAULT)) == 1


def test_tool_error_only_targets_named_tool() -> None:
    p = plan(FaultSpec(kind=FaultKind.TOOL_ERROR, target_agent="research", params={"tool": "other"}))
    with traced_run():
        p.before_tool("research", "search_products")  # no raise


def test_corrupt_state_removes_field() -> None:
    p = plan(FaultSpec(kind=FaultKind.CORRUPT_STATE, target_agent="research"))
    with traced_run() as run:
        update = in_agent("research", lambda: p.transform_state("research", {"facts": ["k1"], "other": 1}))
        assert "facts" not in update and update["other"] == 1
        (fault,) = run.events(EventType.INJECTED_FAULT)
        assert fault.output_payload is not None
        assert fault.output_payload["original_value"] == ["k1"]
        assert fault.output_payload["injected_value"] is None
        (state_update,) = run.events(EventType.STATE_UPDATE)
        assert state_update.is_injected


def test_corrupt_state_custom_field() -> None:
    p = plan(FaultSpec(kind=FaultKind.CORRUPT_STATE, target_agent="planner", params={"field": "plan"}))
    with traced_run():
        assert p.transform_state("planner", {"plan": {}, "x": 1}) == {"x": 1}


def test_memory_poison_replaces_number_after_colon_and_marks_next_save() -> None:
    import observability

    p = plan(FaultSpec(kind=FaultKind.MEMORY_POISON, target_agent="research"))
    with traced_run() as run:

        def body() -> dict[str, Any]:
            poisoned = p.transform_memory_fact("research", "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
            assert poisoned == "Volta X1 range_km: 40"  # "X1" is untouched
            untouched = p.transform_memory_fact("research", "scooter:volta-x1:price_inr", "Volta X1 price_inr: 1")
            assert untouched == "Volta X1 price_inr: 1"
            with observability.span(EventType.MEMORY_SAVE):
                pass
            return {}

        in_agent("research", body)
        (save,) = run.events(EventType.MEMORY_SAVE)
        assert save.is_injected
        assert save.metadata["original_value"] == "Volta X1 range_km: 115"
        assert save.metadata["injected_value"] == "Volta X1 range_km: 40"
        (fault,) = run.events(EventType.INJECTED_FAULT)
        assert not fault.is_injected  # evidence, not the altered step
        (update,) = run.events(EventType.STATE_UPDATE)
        assert not update.is_injected


def test_memory_poison_custom_value_and_key() -> None:
    spec = FaultSpec(
        kind=FaultKind.MEMORY_POISON,
        target_agent="research",
        params={"fact_key": "scooter:zippa-city:price_inr", "value": 5},
    )
    p = plan(spec)
    with traced_run():
        assert (
            p.transform_memory_fact("research", "scooter:zippa-city:price_inr", "Z price_inr: 99000")
            == "Z price_inr: 5"
        )


def test_memory_poison_requires_fact_key_and_numeric_value() -> None:
    with pytest.raises(UnknownFaultError):
        FaultPlan.from_specs([FaultSpec(kind=FaultKind.MEMORY_POISON, target_agent="research")])
    with pytest.raises(UnknownFaultError):
        plan(FaultSpec(kind=FaultKind.MEMORY_POISON, target_agent="research", params={"value": "lots"}))


def test_validation_failure_forces_fail_and_marks_validation_span() -> None:
    import observability

    p = plan(FaultSpec(kind=FaultKind.VALIDATION_FAILURE, target_agent="validator"))
    with traced_run() as run:

        def body() -> dict[str, Any]:
            with observability.span(EventType.VALIDATION_RESULT):
                assert p.force_validation_failure("validator") is True
            return {}

        in_agent("validator", body)
        (result,) = run.events(EventType.VALIDATION_RESULT)
        assert result.is_injected and result.metadata["injected_value"] == "fail"


def test_new_kind_is_one_registered_class() -> None:
    class Probe(FaultHandler):
        kind = FaultKind.TOOL_ERROR

    assert Probe(FaultSpec(kind=FaultKind.TOOL_ERROR, target_agent="research")).transform_output({"a": 1}) == {"a": 1}
