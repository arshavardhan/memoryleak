"""`summarize`: benchmark metrics over many scored runs, with pass/fail against thresholds. Pure."""

from __future__ import annotations

import math
from statistics import mean

from evaluation.models import EvalSummary, KindResult, RunScore, Thresholds


def _mean(values: list[float]) -> float | None:
    return round(mean(values), 4) if values else None


def _percentile(values: list[int], q: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))]


def summarize(scores: list[RunScore], thresholds: Thresholds | None = None) -> EvalSummary:
    t = thresholds or Thresholds()
    healthy = [s for s in scores if not s.fault_kinds]
    faulty = [s for s in scores if s.fault_kinds]
    per: dict[str, KindResult] = {}
    for s in faulty:
        for kind in s.fault_kinds:
            r = per.setdefault(kind, KindResult(runs=0, detected=0, root_cause_correct=0))
            r.runs += 1
            r.detected += int(bool(s.fault_detected))
            r.root_cause_correct += int(bool(s.root_cause_correct))

    pass_rate = _mean([1.0 if s.passed else 0.0 for s in healthy])
    quality = _mean([s.quality_score for s in healthy])
    detection = _mean([1.0 if s.fault_detected else 0.0 for s in faulty])
    root_acc = _mean([1.0 if s.root_cause_correct else 0.0 for s in faulty])
    token_values = [s.total_tokens for s in scores if s.total_tokens is not None]

    failures: list[str] = []
    if not scores:
        failures.append("no runs were scored")
    if healthy and pass_rate is not None and pass_rate < t.min_healthy_pass_rate:
        failures.append(f"healthy pass rate {pass_rate:.0%} < {t.min_healthy_pass_rate:.0%}")
    if healthy and quality is not None and quality < t.min_quality_score:
        failures.append(f"mean quality score {quality:.1f} < {t.min_quality_score:.1f}")
    if faulty and detection is not None and detection < t.min_detection_rate:
        failures.append(f"fault detection rate {detection:.0%} < {t.min_detection_rate:.0%}")
    if faulty and root_acc is not None and root_acc < t.min_root_cause_accuracy:
        failures.append(f"root-cause accuracy {root_acc:.0%} < {t.min_root_cause_accuracy:.0%}")

    return EvalSummary(
        healthy_runs=len(healthy),
        healthy_pass_rate=pass_rate,
        mean_quality_score=quality,
        mean_claim_accuracy=_mean([s.claim_accuracy for s in healthy if s.claim_accuracy is not None]),
        decision_accuracy=_mean(
            [1.0 if s.decision_correct else 0.0 for s in healthy if s.decision_correct is not None]
        ),
        mean_grounding_rate=_mean([s.grounding_rate for s in healthy if s.grounding_rate is not None]),
        fault_runs=len(faulty),
        detection_rate=detection,
        root_cause_accuracy=root_acc,
        per_fault=per,
        mean_trace_integrity=_mean([s.trace_integrity for s in scores]),
        latency_p50_ms=_percentile([s.duration_ms for s in scores if s.duration_ms is not None], 0.5),
        latency_p95_ms=_percentile([s.duration_ms for s in scores if s.duration_ms is not None], 0.95),
        mean_tokens_per_run=_mean([float(v) for v in token_values]),
        total_retries=sum(s.retries for s in scores),
        first_pass_rate=_mean([1.0 if s.first_pass else 0.0 for s in healthy if s.first_pass is not None]),
        mean_step_attempts=_mean([float(a) for s in healthy for a in s.step_attempts.values()]),
        passed=not failures,
        failures=failures,
    )
