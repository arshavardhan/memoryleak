"""`analyze_run`: the earliest evidenced failure and everything it affected. Pure; no I/O."""

from __future__ import annotations

from itertools import pairwise
from typing import Literal

from causal_analysis.labels import describe, label, value_part
from causal_analysis.links import LinkIndex
from shared.models import Dependency, Event, EventStatus, EventType, RootCauseReport, Run

FAULTY_FLAGS = frozenset(
    {"schema_invalid", "tool_exception", "validation_failed", "injected", "manual", "guardrail_blocked"}
)
CONFIRMING_FLAGS = frozenset({"injected", "schema_invalid", "tool_exception", "guardrail_blocked"})
NOT_CANDIDATES = frozenset({EventType.INJECTED_FAULT, EventType.RUN_STARTED, EventType.RUN_COMPLETED})


def is_faulty(e: Event) -> bool:
    if e.event_type in NOT_CANDIDATES:
        return False
    return e.status is EventStatus.FAILED or e.is_injected or bool(FAULTY_FLAGS & set(e.flags))


def is_confirmed(e: Event) -> bool:
    return e.is_injected or e.status is EventStatus.FAILED or bool(CONFIRMING_FLAGS & set(e.flags))


def latest_attempts(events: list[Event]) -> dict[str, int]:
    """Highest attempt recorded per retryable step (events carry metadata step/attempt)."""
    out: dict[str, int] = {}
    for e in events:
        step, attempt = e.metadata.get("step"), e.metadata.get("attempt")
        if isinstance(step, str) and isinstance(attempt, int):
            out[step] = max(out.get(step, 0), attempt)
    return out


def is_superseded(e: Event, latest: dict[str, int]) -> bool:
    """From an attempt that a gate rejected and the workflow retried, or a call a fallback model
    redid (`metadata.recovered_by`): not the run's final word."""
    if e.metadata.get("recovered_by"):
        return True
    step, attempt = e.metadata.get("step"), e.metadata.get("attempt")
    return isinstance(step, str) and isinstance(attempt, int) and attempt < latest.get(step, attempt)


def _after_last_resume(events: list[Event]) -> list[Event]:
    """A resumed run recovered from what failed before it resumed: consider only what came after."""
    ordered = sorted(events, key=lambda e: e.sequence or 0)
    marks = [i for i, e in enumerate(ordered) if e.event_type is EventType.STATE_UPDATE and e.metadata.get("resumed")]
    return ordered[marks[-1] + 1 :] if marks else ordered


def _retry_evidence(events: list[Event]) -> list[str]:
    lines = []
    for e in sorted(events, key=lambda e: e.sequence or 0):
        if e.event_type is EventType.VALIDATION_RESULT and "gate_retry" in e.flags:
            out = e.output_payload or {}
            problems = [
                f"{p.get('check')} {p.get('fact_key')}" for p in out.get("failed_claims") or [] if isinstance(p, dict)
            ]
            lines.append(
                f"{out.get('gate')} rejected {out.get('step')} attempt {out.get('attempt')} of "
                f"{out.get('max_attempts')} ({'; '.join(problems[:4]) or 'no detail'}) and retried it"
            )
    return lines


def terminal_failure(events: list[Event]) -> Event | None:
    latest = latest_attempts(events)
    ordered = [e for e in _after_last_resume(events) if not is_superseded(e, latest)]
    validations = [e for e in ordered if e.event_type is EventType.VALIDATION_RESULT and e.status is EventStatus.FAILED]
    if validations:
        return validations[-1]
    failed = [e for e in ordered if e.status is EventStatus.FAILED and e.event_type not in NOT_CANDIDATES]
    return failed[-1] if failed else None


def _failed_claim_keys(terminal: Event) -> list[str]:
    claims = (terminal.output_payload or {}).get("failed_claims") or []
    return [str(c.get("fact_key")) for c in claims if isinstance(c, dict) and c.get("fact_key")]


def _root_evidence(e: Event) -> str:
    md = e.metadata
    if e.is_injected and "original_value" in md:
        return (
            f"{describe(e)} was injected (original {value_part(md.get('original_value'))}, "
            f"injected {value_part(md.get('injected_value'))})"
        )
    if e.status is EventStatus.FAILED:
        detail = f": {e.error_type}: {e.error_message}" if e.error_type else ""
        flags = f" [{', '.join(e.flags)}]" if e.flags else ""
        return f"{describe(e)} failed{detail}{flags}"
    if e.flags:
        return f"{describe(e)} was flagged: {', '.join(e.flags)}"
    content = (e.input_payload or {}).get("content")
    return f"{describe(e)} stored {content!r}" if content is not None else f"{describe(e)} is not marked faulty"


def _fault_evidence(e: Event) -> str:
    out = e.output_payload or {}
    return (
        f"injected_fault {out.get('kind')} on {out.get('target_agent')}: "
        f"{value_part(out.get('original_value'))} → {value_part(out.get('injected_value'))}"
    )


def _terminal_evidence(e: Event) -> list[str]:
    if e.event_type is EventType.VALIDATION_RESULT:
        claims = (e.output_payload or {}).get("failed_claims") or []
        lines = [
            f"validation_result failed: {c.get('fact_key')} expected {c.get('expected')}, got {c.get('actual')}"
            for c in claims
            if isinstance(c, dict)
        ]
        return lines or ["validation_result failed with no wrong claims (verdict forced)"]
    return [f"terminal failure: {_root_evidence(e)}"]


def _none(run: Run, reason: str) -> RootCauseReport:
    return RootCauseReport(
        run_id=run.run_id,
        root_cause_event_id=None,
        confidence="none",
        reason=reason,
        evidence=[],
        affected_event_ids=[],
        impact_path=[],
    )


def analyze_run(run: Run, events: list[Event], deps: list[Dependency]) -> RootCauseReport:
    terminal = terminal_failure(events)
    if terminal is None:
        return _none(run, "No failure was recorded in this run.")

    idx = LinkIndex(events, deps)
    latest = latest_attempts(events)
    ancestors = idx.reachable(terminal.event_id, idx.upstream)
    faulty = [a for a in ancestors if is_faulty(idx.events[a]) and not is_superseded(idx.events[a], latest)]
    root_id = min(faulty, key=idx.seq) if faulty else terminal.event_id
    root = idx.events[root_id]
    evidence: list[str] = []

    if root_id == terminal.event_id and not (terminal.is_injected or "injected" in terminal.flags):
        keys = _failed_claim_keys(terminal)
        saves = [
            idx.events[a]
            for a in ancestors
            if idx.events[a].event_type is EventType.MEMORY_SAVE
            and ((idx.events[a].output_payload or {}).get("fact_key") in keys)
        ]
        if saves:
            root = max(saves, key=lambda e: e.sequence or 0)
            root_id = root.event_id
            evidence.append(
                f"no upstream step was marked faulty; the validator named {label(root).split(' v')[0]}, "
                f"and {describe(root)} is the newest recorded write of it that the failing path consumed"
            )

    confidence: Literal["confirmed", "suspected"] = (
        "confirmed" if is_faulty(root) and is_confirmed(root) else "suspected"
    )

    path = idx.shortest_path(root_id, terminal.event_id)
    if not path:  # cannot happen when root is an ancestor; kept honest rather than invented
        path = [root_id] if root_id == terminal.event_id else []
    consumed_desc = idx.reachable(root_id, lambda i: sorted(idx.consumers.get(i, []), key=idx.seq))
    affected = sorted((set(consumed_desc) | set(path)) - {root_id}, key=idx.seq)

    evidence.insert(0, _root_evidence(root))
    evidence.extend(_fault_evidence(e) for e in events if e.event_type is EventType.INJECTED_FAULT)
    if len(path) > 1:
        evidence.append("impact path: " + " → ".join(describe(idx.events[p]) for p in path))
    for producer, consumer in pairwise(path):
        if (consumer, producer) in idx.derived:
            evidence.append(
                f"link {describe(idx.events[producer])} → {describe(idx.events[consumer])} was not recorded by the "
                "search; it is derived from the search's recorded results (version written by that save)"
            )
    evidence.extend(_retry_evidence(events))
    evidence.extend(_terminal_evidence(terminal))

    if root_id == terminal.event_id:
        reason = f"{describe(root)} failed and no recorded link leads to an earlier faulty step."
    else:
        reason = (
            f"The earliest faulty step upstream of {describe(terminal)} is {describe(root)}"
            f" ({confidence}); it reached the failure through {len(path) - 1} recorded link(s)."
        )
    return RootCauseReport(
        run_id=run.run_id,
        root_cause_event_id=root_id,
        confidence=confidence,
        reason=reason,
        evidence=evidence,
        affected_event_ids=affected,
        impact_path=path,
    )
