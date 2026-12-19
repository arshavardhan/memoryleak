from __future__ import annotations

import json
from uuid import UUID

import pytest

from app_core import Container
from ml_testing import POISON
from shared.errors import NotFound, ValidationFailed
from shared.models import FaultSpec


def test_score_a_run(container: Container) -> None:
    run_id = container.run_service.start()
    container.run_service.wait(run_id, 30)
    s = container.evaluation_service.score(run_id)
    assert s.passed and s.quality_score == 100.0 and s.decision_correct
    with pytest.raises(NotFound):
        container.evaluation_service.score(UUID(int=1))


def test_benchmark_end_to_end_passes_every_threshold(container: Container) -> None:
    seen: list[str] = []
    report = container.evaluation_service.benchmark(
        healthy_runs=3, fault_repeats=1, on_run=lambda s: seen.append(s.status.value)
    )
    m = report.summary
    assert len(report.runs) == 9 and len(seen) == 9
    assert (m.healthy_runs, m.fault_runs) == (3, 6)
    assert (m.healthy_pass_rate, m.mean_quality_score, m.decision_accuracy) == (1.0, 100.0, 1.0)
    assert (m.detection_rate, m.root_cause_accuracy, m.mean_trace_integrity) == (1.0, 1.0, 1.0)
    assert set(m.per_fault) == {
        "memory_poison",
        "tool_error",
        "corrupt_state",
        "wrong_output",
        "validation_failure",
        "prompt_injection",
    }
    assert m.passed and m.failures == [] and report.chat_model == "gpt-4o-mini"
    saved = sorted((container.settings.MEMORY_LEAK_HOME / "evals").glob("eval-*.json"))
    assert len(saved) == 1 and json.loads(saved[0].read_text())["summary"]["passed"] is True
    assert container.evaluation_service.latest_report().summary == m


def test_benchmark_validates_sizes(container: Container) -> None:
    with pytest.raises(ValidationFailed):
        container.evaluation_service.benchmark(healthy_runs=0, fault_repeats=0)
    with pytest.raises(NotFound):
        container.evaluation_service.latest_report()


def test_single_fault_benchmark(container: Container) -> None:
    report = container.evaluation_service.benchmark(
        healthy_runs=0, fault_repeats=2, faults=(FaultSpec.model_validate(POISON),)
    )
    assert report.summary.per_fault["memory_poison"].runs == 2 and report.summary.passed
