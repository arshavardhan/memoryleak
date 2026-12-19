"""`score_run`: a deterministic scorecard for one recorded run. Pure; imports only `shared`."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from evaluation.models import GroundTruth, RunScore
from shared.models import Dependency, Event, EventType, RootCauseReport, Run, RunStatus

QUALITY_WEIGHTS = {
    "claim_accuracy": 30.0,
    "decision_correct": 20.0,
    "grounding_rate": 20.0,
    "coverage": 15.0,
    "trace_integrity": 10.0,
    "retrieval_recall": 5.0,
}
FAULT_WEIGHTS = {"fault_detected": 50.0, "root_cause_correct": 40.0, "trace_integrity": 10.0}
PASS_SCORE = 90.0


def _value(content: str) -> str:
    return content.rpartition(": ")[2]


def _ratio(hits: int, total: int) -> float | None:
    return None if total == 0 else round(hits / total, 4)


def _last(events: Iterable[Event], event_type: EventType, agent: str | None = None) -> Event | None:
    found = [e for e in events if e.event_type is event_type and (agent is None or e.agent_name == agent)]
    return found[-1] if found else None


def _report(events: list[Event]) -> dict[str, Any] | None:
    update = _last(events, EventType.STATE_UPDATE, "analysis")
    report = (update.output_payload or {}).get("report") if update else None
    return report if isinstance(report, dict) else None


def _retrieved(events: list[Event]) -> dict[str, str]:
    out: dict[str, str] = {}
    for e in events:
        if e.event_type is EventType.MEMORY_SEARCH and e.agent_name == "analysis":
            for r in (e.output_payload or {}).get("results") or []:
                if isinstance(r, dict) and r.get("fact_key") and r.get("content") is not None:
                    out.setdefault(str(r["fact_key"]), str(r["content"]))
    return out


def _required(report: dict[str, Any], truth: GroundTruth) -> list[str]:
    considered = [str(s) for s in report.get("considered_scooters") or []]
    keys = [f"scooter:{s}:{f}" for s in considered for f in truth.comparison_fields]
    rec = report.get("recommended_scooter")
    if rec:
        keys += [f"scooter:{rec}:{f}" for f in truth.detail_fields]
    return keys


def trace_checks(events: list[Event], deps: list[Dependency]) -> tuple[int, int, int, list[str]]:
    """(passed, total, derived_links, issues) for the run's recorded trace."""
    issues: list[str] = []
    checks = 0
    passed = 0
    ordered = sorted(events, key=lambda e: e.sequence or 0)
    by_id = {e.event_id: e for e in ordered}

    def check(ok: bool, problem: str) -> None:
        nonlocal checks, passed
        checks += 1
        if ok:
            passed += 1
        else:
            issues.append(problem)

    check([e.sequence for e in ordered] == list(range(1, len(ordered) + 1)), "event sequences have gaps")
    check(any(e.event_type is EventType.RUN_STARTED for e in ordered), "no run_started event")
    check(any(e.event_type is EventType.RUN_COMPLETED for e in ordered), "no run_completed event")
    for e in ordered:
        if e.event_type is not EventType.RUN_STARTED:
            check(e.parent_event_id in by_id, f"{e.event_type.value} #{e.sequence} has no recorded parent")
    run_started = next((e for e in ordered if e.event_type is EventType.RUN_STARTED), None)
    initial = set(((run_started.input_payload or {}).get("state") or {}) if run_started else {})
    for e in (e for e in ordered if e.event_type is EventType.AGENT_STARTED):
        state = (e.input_payload or {}).get("state") or {}
        seen = {k for k, v in state.items() if v not in (None, {}, [])}  # empty reducer defaults are not inputs
        if seen <= initial:
            continue  # reads only the run's input (the first step, or it re-run after a resume)
        check(bool(e.caused_by_event_ids), f"agent {e.agent_name} records no input it consumed")
    writer = {
        str((e.output_payload or {}).get("version_id")): e.event_id
        for e in ordered
        if e.event_type is EventType.MEMORY_SAVE and not e.metadata.get("unchanged")
    }
    derived = 0
    for e in ordered:
        if e.event_type is not EventType.MEMORY_SEARCH:
            continue
        expected = {
            writer[str(r.get("version_id"))]
            for r in (e.output_payload or {}).get("results") or []
            if isinstance(r, dict) and str(r.get("version_id")) in writer
        }
        missing = expected - set(e.caused_by_event_ids)
        derived += len(missing)
        check(not missing, f"memory_search #{e.sequence} did not record {len(missing)} save(s) it returned")
    for done in (e for e in ordered if e.event_type is EventType.AGENT_COMPLETED):
        inside = {
            e.event_id
            for e in ordered
            if e.event_type is EventType.MEMORY_SEARCH and e.parent_event_id == done.parent_event_id
        }
        if inside:
            check(inside <= set(done.caused_by_event_ids), f"agent {done.agent_name} did not record its searches")
    recorded = {(d.event_id, d.depends_on_event_id) for d in deps}
    for e in ordered:
        if e.parent_event_id in by_id:
            check((e.event_id, e.parent_event_id) in recorded, f"{e.event_type.value} #{e.sequence} parent row missing")
    return passed, checks, derived, issues


def gate_stats(events: list[Event]) -> tuple[dict[str, int], int, bool | None, int]:
    """(attempts per gated step, gate rejections, every gate passed first time?, drift warnings)."""
    attempts: dict[str, int] = {}
    rejections = 0
    drift = 0
    gates = [e for e in events if e.event_type is EventType.VALIDATION_RESULT and e.metadata.get("step")]
    for e in gates:
        step, attempt = str(e.metadata["step"]), e.metadata.get("attempt")
        if isinstance(attempt, int):
            attempts[step] = max(attempts.get(step, 0), attempt)
        out = e.output_payload or {}
        rejections += int(out.get("verdict") in ("retry", "fail"))
        drift += len(out.get("warnings") or [])
    return attempts, rejections, (rejections == 0) if gates else None, drift


def score_run(
    run: Run,
    events: list[Event],
    deps: list[Dependency],
    report: RootCauseReport | None,
    truth: GroundTruth,
) -> RunScore:
    ordered = sorted(events, key=lambda e: e.sequence or 0)
    by_id = {e.event_id: e for e in ordered}
    issues: list[str] = []
    answer = _report(ordered)
    claims = [c for c in (answer or {}).get("claims") or [] if isinstance(c, dict)]
    retrieved = _retrieved(ordered)

    claim_accuracy = grounding = coverage = recall = None
    decision: bool | None = None
    if answer is not None:
        correct = sum(1 for c in claims if truth.facts.get(str(c.get("fact_key"))) == str(c.get("value")))
        grounded = sum(
            1
            for c in claims
            if str(c.get("fact_key")) in retrieved and _value(retrieved[str(c.get("fact_key"))]) == str(c.get("value"))
        )
        claim_accuracy, grounding = _ratio(correct, len(claims)), _ratio(grounded, len(claims))
        required = _required(answer, truth)
        present = {str(c.get("fact_key")) for c in claims}
        coverage = _ratio(sum(1 for k in required if k in present), len(required))
        recall = _ratio(sum(1 for k in required if k in retrieved), len(required))
        if truth.best_choice is not None:
            decision = answer.get("recommended_scooter") == truth.best_choice
        for c in claims:
            key, value = str(c.get("fact_key")), str(c.get("value"))
            if key in truth.facts and truth.facts[key] != value:
                issues.append(f"wrong claim {key}: {value} (true value {truth.facts[key]})")
        if decision is False:
            issues.append(
                f"recommended {answer.get('recommended_scooter')}; the selection rule picks {truth.best_choice}"
            )
        if coverage is not None and coverage < 1:
            issues.append(f"{len([k for k in required if k not in present])} required claim(s) missing")
    elif run.status is not RunStatus.RUNNING:
        issues.append("the run produced no answer")

    t_passed, t_total, derived, trace_issues = trace_checks(ordered, deps)
    trace = round(t_passed / t_total, 4) if t_total else 1.0
    issues += trace_issues

    faults = [f.kind.value for f in run.faults]
    detected = root_ok = None
    if faults:
        detected = run.status is RunStatus.FAILED
        root = by_id.get(report.root_cause_event_id) if report and report.root_cause_event_id else None
        root_ok = bool(root and (root.is_injected or "injected" in root.flags))
        if not detected:
            issues.append("fault injected but the run did not fail")
        if not root_ok:
            issues.append("root cause is not the injected step")

    step_attempts, rejections, first_pass, drift = gate_stats(ordered)
    for step, n in step_attempts.items():
        if n > 1:
            issues.append(f"step {step} needed {n} attempts (a gate rejected attempt {n - 1})")
    if drift:
        issues.append(f"{drift} retrieved fact(s) differ from the baseline value (memory drift)")

    llm = [e for e in ordered if e.event_type is EventType.LLM_CALL]
    tokens = (
        None
        if any(e.usage is None or e.usage.total_tokens is None for e in llm)
        else sum(e.usage.total_tokens or 0 for e in llm if e.usage)
    )
    start = next((e for e in ordered if e.event_type is EventType.RUN_STARTED), None)
    end = next((e for e in reversed(ordered) if e.event_type is EventType.RUN_COMPLETED), None)
    duration = (
        round(((end.ended_at or end.started_at) - start.started_at).total_seconds() * 1000) if start and end else None
    )

    metrics: dict[str, float] = {
        "claim_accuracy": claim_accuracy or 0.0,
        "decision_correct": 1.0 if decision else 0.0,
        "grounding_rate": grounding or 0.0,
        "coverage": coverage or 0.0,
        "trace_integrity": trace,
        "retrieval_recall": recall or 0.0,
        "fault_detected": 1.0 if detected else 0.0,
        "root_cause_correct": 1.0 if root_ok else 0.0,
    }
    weights = FAULT_WEIGHTS if faults else QUALITY_WEIGHTS
    if not faults and truth.best_choice is None:
        weights = {k: v for k, v in weights.items() if k != "decision_correct"}
    score = round(100 * sum(metrics[k] * w for k, w in weights.items()) / sum(weights.values()), 2)
    passed = bool(detected and root_ok) if faults else run.status is RunStatus.SUCCEEDED and score >= PASS_SCORE
    return RunScore(
        run_id=run.run_id,
        status=run.status,
        is_sandbox=run.is_sandbox,
        fault_kinds=faults,
        claim_accuracy=claim_accuracy,
        grounding_rate=grounding,
        coverage=coverage,
        retrieval_recall=recall,
        decision_correct=decision,
        trace_integrity=trace,
        derived_links=derived,
        fault_detected=detected,
        root_cause_correct=root_ok,
        root_cause_confidence=report.confidence if report else None,
        duration_ms=duration,
        llm_calls=len(llm),
        retries=sum(int(e.metadata.get("retries", 0) or 0) for e in llm),
        total_tokens=tokens,
        step_attempts=step_attempts,
        gate_rejections=rejections,
        first_pass=first_pass,
        memory_drift=drift,
        quality_score=score,
        passed=passed,
        issues=issues,
    )
