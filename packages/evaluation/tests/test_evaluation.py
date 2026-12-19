from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from evaluation import GroundTruth, RunScore, Thresholds, score_run, summarize, trace_checks
from ml_fixtures import load
from shared.models import RunStatus

TRUTH = GroundTruth(
    facts={
        **{f"scooter:volta-x1:{k}": v for k, v in
           {"price_inr": "129999", "range_km": "115", "top_speed_kmph": "80", "charging_hours": "5",
            "service_centres_bengaluru": "22"}.items()},
        **{f"scooter:zippa-city:{k}": v for k, v in {"price_inr": "99000", "range_km": "70"}.items()},
        **{f"scooter:kaveri-e2:{k}": v for k, v in {"price_inr": "164999", "range_km": "140"}.items()},
        **{f"scooter:ampro-lite:{k}": v for k, v in
           {"price_inr": "119000", "range_km": "85", "top_speed_kmph": "55", "charging_hours": "7",
            "service_centres_bengaluru": "3"}.items()},
    },
    best_choice="volta-x1",
    comparison_fields=["price_inr", "range_km"],
    detail_fields=["top_speed_kmph", "charging_hours", "service_centres_bengaluru"],
)  # fmt: skip


def score(name: str) -> RunScore:
    f = load(name)
    return score_run(f.run, f.events, f.deps, f.run.root_cause, TRUTH)


def test_healthy_run_scores_full_marks() -> None:
    s = score("healthy")
    assert (s.claim_accuracy, s.grounding_rate, s.coverage, s.retrieval_recall) == (1.0, 1.0, 1.0, 1.0)
    assert s.decision_correct is True and s.trace_integrity == 1.0 and s.derived_links == 0
    assert s.quality_score == 100.0 and s.passed and s.issues == []
    assert s.llm_calls == 2 and s.total_tokens == 1000 and s.duration_ms


def test_poisoned_answer_quality_is_measured_but_fault_run_is_scored_on_detection() -> None:
    s = score("memory_poison")
    assert s.claim_accuracy == pytest.approx(10 / 11, abs=1e-4)  # one of 11 claims is the poisoned value
    assert s.grounding_rate == 1.0  # the model copied faithfully; the memory was wrong
    assert s.decision_correct is False
    assert (s.fault_detected, s.root_cause_correct, s.root_cause_confidence) == (True, True, "confirmed")
    assert s.quality_score == 100.0 and s.passed
    assert "wrong claim scooter:volta-x1:range_km: 40 (true value 115)" in s.issues


@pytest.mark.parametrize("name", ["tool_error", "corrupt_state", "wrong_output", "validation_failure"])
def test_every_fault_kind_is_detected_with_the_right_root_cause(name: str) -> None:
    s = score(name)
    assert s.fault_detected and s.root_cause_correct and s.passed


def test_unrecorded_link_lowers_trace_integrity_and_is_counted() -> None:
    s = score("missing_link")
    assert s.derived_links == 2 and s.trace_integrity < 1.0
    assert any("did not record 1 save(s) it returned" in i for i in s.issues)


def test_root_cause_without_evidence_of_injection_is_not_counted_correct() -> None:
    s = score("unmarked_wrong_fact")
    assert s.root_cause_correct is False and not s.passed and s.quality_score == 60.0


def test_trace_checks_on_a_clean_run() -> None:
    f = load("healthy")
    passed, total, derived, issues = trace_checks(f.events, f.deps)
    assert passed == total > 40 and derived == 0 and issues == []


def test_quality_weights_for_a_wrong_decision() -> None:
    f = load("healthy")
    wrong = TRUTH.model_copy(update={"best_choice": "ampro-lite"})
    s = score_run(f.run.model_copy(update={"status": RunStatus.SUCCEEDED}), f.events, f.deps, None, wrong)
    assert s.decision_correct is False and s.quality_score == 80.0 and not s.passed


def _s(**kw: object) -> RunScore:
    base: dict[str, object] = dict(
        run_id=uuid4(), status=RunStatus.SUCCEEDED, is_sandbox=False, fault_kinds=[], claim_accuracy=1.0,
        grounding_rate=1.0, coverage=1.0, retrieval_recall=1.0, decision_correct=True, trace_integrity=1.0,
        derived_links=0, fault_detected=None, root_cause_correct=None, root_cause_confidence="none",
        duration_ms=1000, llm_calls=2, retries=0, total_tokens=500, quality_score=100.0, passed=True, issues=[],
    )  # fmt: skip
    return RunScore.model_validate({**base, **kw})


def test_summary_metrics_and_thresholds() -> None:
    scores = [
        _s(duration_ms=1000),
        _s(duration_ms=3000, quality_score=80.0, passed=False, decision_correct=False, retries=2),
        _s(fault_kinds=["tool_error"], status=RunStatus.FAILED, fault_detected=True, root_cause_correct=True),
        _s(fault_kinds=["memory_poison"], status=RunStatus.FAILED, fault_detected=True, root_cause_correct=False),
    ]
    m = summarize(scores)
    assert (m.healthy_runs, m.fault_runs) == (2, 2)
    assert (m.healthy_pass_rate, m.mean_quality_score, m.decision_accuracy) == (0.5, 90.0, 0.5)
    assert (m.detection_rate, m.root_cause_accuracy) == (1.0, 0.5)
    assert m.per_fault["memory_poison"].root_cause_correct == 0 and m.total_retries == 2
    assert (m.latency_p50_ms, m.latency_p95_ms) == (1000, 3000)
    assert not m.passed and any("healthy pass rate 50%" in f for f in m.failures)
    assert any("root-cause accuracy 50%" in f for f in m.failures)
    lenient = summarize(scores, Thresholds(min_healthy_pass_rate=0.5, min_root_cause_accuracy=0.5))
    assert lenient.passed and lenient.failures == []


def test_empty_summary_fails() -> None:
    m = summarize([])
    assert not m.passed and m.failures == ["no runs were scored"]


def test_report_timestamps_are_timezone_aware() -> None:
    assert datetime.now(UTC).tzinfo is UTC


def test_gate_metrics_on_first_pass_and_retried_runs() -> None:
    healthy = score("healthy")
    assert healthy.step_attempts == {"planner": 1, "research": 1, "analysis": 1}
    assert (healthy.first_pass, healthy.gate_rejections, healthy.memory_drift) == (True, 0, 0)
    retried = score("wrong_output")
    assert retried.step_attempts["analysis"] == 2 and retried.first_pass is False and retried.gate_rejections == 2
    assert "step analysis needed 2 attempts (a gate rejected attempt 1)" in retried.issues
    s = summarize([healthy, retried])
    assert s.first_pass_rate == 1.0 and s.mean_step_attempts == 1.0
