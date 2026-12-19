"""Dashboard read models built from recorded events (ADR 0006). Pure: no I/O, no LLM.

- `summarize_root_cause`: the root cause card ("Poisoned memory fact", a sentence, affected steps).
- `failure_impact`: root cause → direct impact → downstream impact, each with a specific detail.
- `event_detail`: the event inspector (position, duration, relationships, memory information).
- `run_lineage`: per fact: who saved it, which searches returned it, who consumed it, what the
  report claimed.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from causal_analysis.labels import label, value_part
from shared.models import (
    Dependency,
    Event,
    EventDetail,
    EventRef,
    EventStatus,
    EventType,
    FactLineage,
    FailureImpact,
    ImpactStage,
    LineageUse,
    LineageVersion,
    MemoryInfo,
    RootCauseReport,
    RootCauseSummary,
    RunLineage,
)

FAULT_LABELS: dict[str, str] = {
    "memory_poison": "Poisoned memory fact",
    "prompt_injection": "Prompt injection in memory",
    "tool_error": "Tool call failure",
    "corrupt_state": "Corrupted agent state",
    "wrong_output": "Wrong agent output",
    "validation_failure": "Forced validation failure",
}
_FAULT_SENTENCES: dict[str, str] = {
    "memory_poison": "An incorrect memory value was injected during {agent}",
    "prompt_injection": "Instruction text was planted in a memory fact during {agent}",
    "tool_error": "A tool call failed during {agent}",
    "corrupt_state": "{agent}'s state update was corrupted",
    "wrong_output": "{agent}'s output was altered",
    "validation_failure": "The validator was forced to fail",
}
FLAG_LABELS: tuple[tuple[str, str], ...] = (
    ("guardrail_blocked", "Prompt injection blocked by guardrail"),
    ("schema_invalid", "Model reply broke the schema"),
    ("tool_exception", "Tool call failure"),
    ("cancelled", "Run cancelled"),
    ("limit_exceeded", "Run limit reached"),
    ("orphaned", "Process stopped mid-run"),
    ("rejected_by_reviewer", "Rejected by reviewer"),
    ("manual", "Flagged as incorrect by a person"),
    ("validation_failed", "Validation failed"),
)
ERROR_LABELS: dict[str, str] = {
    "ProviderError": "Model server unavailable",
    "EmbeddingError": "Embedding model unavailable",
    "MissingStateError": "Missing agent input",
    "UnknownFaultError": "Invalid fault parameters",
}


def fault_label(kind: str | None) -> str | None:
    return FAULT_LABELS.get(kind or "", kind) if kind else None


def _agent(e: Event | None) -> str | None:
    if e is None:
        return None
    return (e.agent_name or e.node_name or "").replace("_", " ").title() or None


def _ref(e: Event) -> EventRef:
    return EventRef(event_id=e.event_id, sequence=e.sequence, event_type=e.event_type, label=label(e))


def _title(e: Event) -> tuple[str, str | None]:
    if e.is_injected:
        kind = e.metadata.get("fault_kind")
        if not kind:
            return "Injected fault", None
        return fault_label(str(kind)) or "Injected fault", str(kind)
    for flag, text in FLAG_LABELS:
        if flag in e.flags:
            return text, None
    if e.event_type is EventType.ERROR or e.error_type:
        return ERROR_LABELS.get(e.error_type or "", e.error_type or "Error"), None
    return f"Failed {label(e)}", None


def _steps(events: Iterable[Event], exclude: str | None) -> list[str]:
    seen: list[str] = []
    for e in events:
        node = e.node_name or e.agent_name
        if node and node != exclude and node not in seen:
            seen.append(node)
    return seen


def summarize_root_cause(report: RootCauseReport | None, events: list[Event]) -> RootCauseSummary | None:
    if report is None or report.root_cause_event_id is None:
        return None
    by_id = {e.event_id: e for e in events}
    root = by_id.get(report.root_cause_event_id)
    if root is None:
        return None
    title, kind = _title(root)
    agent = _agent(root) or "the run"
    root_node = root.node_name or root.agent_name
    affected = [by_id[i] for i in report.affected_event_ids if i in by_id]
    path = [by_id[i] for i in report.impact_path if i in by_id]
    downstream = _steps(sorted(affected, key=lambda e: e.sequence or 0), root_node)
    consumers = [s.replace("_", " ").title() for s in _steps(path[1:], root_node)]

    lead = _FAULT_SENTENCES.get(kind or "", "{title} during {agent}").format(agent=agent, title=title)
    if not kind:
        lead = f"{title} during {agent}"
    sentence = lead
    if consumers:
        sentence += " and later reached " + ", ".join(consumers)
    terminal = path[-1] if path else None
    if terminal is not None and terminal.event_id != root.event_id:
        sentence += f", ending in {_terminal_phrase(terminal)}"
    return RootCauseSummary(
        title=title,
        description=sentence + ".",
        confidence=report.confidence,
        root_cause_event_id=root.event_id,
        root_agent=root.agent_name,
        fault_kind=kind,
        affected_steps=len(downstream),
    )


def _terminal_phrase(e: Event) -> str:
    if e.event_type is EventType.VALIDATION_RESULT:
        return f"a failed {(e.node_name or 'validation').replace('_', ' ')} check"
    if e.event_type is EventType.ERROR:
        name = e.error_type or "run"
        return f"{'an' if name[:1].lower() in 'aeiou' else 'a'} {name} error"
    return f"a failed {label(e)}"


def describe_event(e: Event, root: Event | None = None) -> str:
    """One specific sentence about what this event did, for impact stages and evidence."""
    t, out, inp = e.event_type, e.output_payload or {}, e.input_payload or {}
    if t is EventType.MEMORY_SAVE:
        key = out.get("fact_key") or inp.get("fact_key")
        text = f"saved {key} = {value_part(out.get('content') or inp.get('content'))}"
        original = e.metadata.get("original_value")
        if e.is_injected and original is not None:
            now = value_part(out.get("content") or inp.get("content"))
            text = f"injected {key} = {now} (was {value_part(original)})"
        return text
    if t is EventType.MEMORY_SEARCH:
        results = [r for r in out.get("results") or [] if isinstance(r, dict)]
        root_version = ((root.output_payload or {}).get("version_id") if root else None) or None
        hit = next((r for r in results if root_version and str(r.get("version_id")) == str(root_version)), None)
        if hit is not None:
            return f"{_agent(e)} retrieved {value_part(hit.get('content'))} for '{inp.get('query')}'"
        return f"{_agent(e)} searched '{inp.get('query')}' ({len(results)} result(s))"
    if t is EventType.VALIDATION_RESULT:
        claims = [c for c in out.get("failed_claims") or [] if isinstance(c, dict)]
        where = (e.node_name or "validator").replace("_", " ")
        if out.get("blocked"):
            return f"{where} blocked {len(out['blocked'])} fact(s): {out['blocked'][0].get('fact_key')}"
        if claims:
            c = claims[0]
            more = f" (+{len(claims) - 1} more)" if len(claims) > 1 else ""
            return f"{where} flagged {c.get('fact_key')}: expected {c.get('expected')}, got {c.get('actual')}{more}"
        return f"{where} verdict {out.get('verdict') or e.status.value}"
    if t is EventType.ERROR or e.error_type:
        return f"{e.error_type}: {e.error_message or ''}".strip(": ")
    if t is EventType.STATE_UPDATE:
        fields = sorted(out)
        return f"{e.node_name or e.agent_name} wrote {', '.join(fields) or 'nothing'}" + (
            " (injected)" if e.is_injected else ""
        )
    if t is EventType.LLM_CALL:
        return f"model {e.model_name or ''} call {e.status.value}".replace("  ", " ")
    if t is EventType.TOOL_CALL:
        return f"tool {e.tool_name} {e.status.value}"
    return f"{label(e)} {e.status.value}"


def failure_impact(run_id: UUID, report: RootCauseReport | None, events: list[Event]) -> FailureImpact:
    summary = summarize_root_cause(report, events)
    if report is None or summary is None:
        return FailureImpact(run_id=run_id, summary=summary, stages=[], affected_event_ids=[])
    by_id = {e.event_id: e for e in events}
    path = [by_id[i] for i in report.impact_path if i in by_id]
    root = by_id[report.root_cause_event_id]  # type: ignore[index]
    root_node = root.node_name or root.agent_name

    def stage(kind: Any, e: Event) -> ImpactStage:
        who = (e.node_name or e.agent_name or "run").replace("_", " ").title()
        return ImpactStage(
            stage=kind,
            event_id=e.event_id,
            sequence=e.sequence,
            node=e.node_name or e.agent_name,
            title=f"{who}: {label(e)}",
            detail=describe_event(e, root),
        )

    stages = [stage("root_cause", root)]
    rest = [e for e in path if e.event_id != root.event_id]
    plumbing = (EventType.AGENT_STARTED, EventType.AGENT_COMPLETED, EventType.STATE_UPDATE)
    elsewhere = [e for e in rest if (e.node_name or e.agent_name) != root_node]
    direct = next((e for e in elsewhere if e.event_type not in plumbing), elsewhere[0] if elsewhere else None)
    if direct is None and rest:
        direct = rest[0]
    if direct is not None:
        stages.append(stage("direct_impact", direct))
    if rest and rest[-1].event_id != (direct.event_id if direct else None):
        stages.append(stage("downstream_impact", rest[-1]))
    stages[0] = stages[0].model_copy(update={"title": f"{_agent(root) or 'Run'}: {summary.title}"})
    return FailureImpact(run_id=run_id, summary=summary, stages=stages, affected_event_ids=report.affected_event_ids)


def _uuid(v: Any) -> UUID | None:
    try:
        return UUID(str(v)) if v else None
    except ValueError:
        return None


def memory_info(e: Event) -> MemoryInfo | None:
    out, inp = e.output_payload or {}, e.input_payload or {}
    if e.event_type is EventType.MEMORY_SAVE:
        return MemoryInfo(
            fact_key=out.get("fact_key") or inp.get("fact_key"),
            fact_id=_uuid(out.get("fact_id")),
            version_id=_uuid(out.get("version_id")),
            version=out.get("version"),
            scope=inp.get("scope"),
            value=out.get("content") or inp.get("content"),
            original_value=e.metadata.get("original_value"),
            injected_value=e.metadata.get("injected_value"),
            diverges_from_baseline=e.metadata.get("diverges_from_baseline"),
        )
    if e.event_type is EventType.MEMORY_SEARCH:
        return MemoryInfo(
            fact_key=None,
            fact_id=None,
            version_id=None,
            version=None,
            scope=inp.get("scope"),
            value=None,
            results=[r for r in out.get("results") or [] if isinstance(r, dict)],
        )
    return None


def event_detail(
    event_id: UUID, events: list[Event], deps: list[Dependency], report: RootCauseReport | None
) -> EventDetail | None:
    ordered = sorted(events, key=lambda e: e.sequence or 0)
    by_id = {e.event_id: e for e in ordered}
    e = by_id.get(event_id)
    if e is None:
        return None
    caused = [by_id[i] for i in e.caused_by_event_ids if i in by_id]
    for d in deps:
        if d.event_id == event_id and d.kind == "consumed" and d.depends_on_event_id in by_id:
            dep = by_id[d.depends_on_event_id]
            if dep not in caused:
                caused.append(dep)
    consumed_by = [x for x in ordered if event_id in x.caused_by_event_ids]
    children = [x for x in ordered if x.parent_event_id == event_id]
    duration = (
        round((e.ended_at - e.started_at).total_seconds() * 1000) if e.ended_at is not None and e.started_at else None
    )
    path = set(report.impact_path) if report else set()
    return EventDetail(
        event=e,
        label=label(e),
        step_index=ordered.index(e) + 1,
        step_count=len(ordered),
        duration_ms=duration,
        is_root_cause=bool(report and report.root_cause_event_id == event_id),
        on_impact_path=event_id in path,
        parent=_ref(by_id[e.parent_event_id]) if e.parent_event_id is not None and e.parent_event_id in by_id else None,
        caused_by=[_ref(x) for x in caused],
        consumed_by=[_ref(x) for x in consumed_by],
        children=[_ref(x) for x in children],
        memory=memory_info(e),
    )


def _final_claims(events: list[Event]) -> dict[str, str]:
    report: dict[str, Any] | None = None
    for e in events:
        if e.event_type is EventType.RUN_COMPLETED:
            report = ((e.output_payload or {}).get("report")) or report
    if report is None:
        for e in events:
            if e.event_type is EventType.STATE_UPDATE and isinstance((e.output_payload or {}).get("report"), dict):
                report = e.output_payload["report"]  # type: ignore[index]
    claims = (report or {}).get("claims") or []
    return {str(c.get("fact_key")): str(c.get("value")) for c in claims if isinstance(c, dict)}


def run_lineage(run_id: UUID, events: list[Event], report: RootCauseReport | None) -> RunLineage:
    ordered = sorted(events, key=lambda e: e.sequence or 0)
    path = set(report.impact_path) if report else set()
    facts: dict[str, FactLineage] = {}
    version_key: dict[str, str] = {}

    def fact(key: str) -> FactLineage:
        if key not in facts:
            facts[key] = FactLineage(
                fact_key=key,
                fact_id=None,
                versions=[],
                retrieved_by=[],
                consumed_by=[],
                claimed_value=None,
                blocked_by_guardrail=False,
                on_impact_path=False,
            )
        return facts[key]

    for e in ordered:
        if e.event_type is EventType.MEMORY_SAVE and e.status is EventStatus.SUCCEEDED:
            out, inp = e.output_payload or {}, e.input_payload or {}
            key = str(out.get("fact_key") or inp.get("fact_key"))
            f = fact(key)
            f.fact_id = f.fact_id or _uuid(out.get("fact_id"))
            if out.get("version_id"):
                version_key[str(out["version_id"])] = key
            f.versions.append(
                LineageVersion(
                    version_id=_uuid(out.get("version_id")),
                    version=out.get("version"),
                    value=value_part(out.get("content") or inp.get("content"), 200),
                    saved_by_event_id=e.event_id,
                    agent=e.agent_name,
                    injected=e.is_injected,
                    diverges_from_baseline=bool(e.metadata.get("diverges_from_baseline")),
                )
            )
            f.on_impact_path = f.on_impact_path or e.event_id in path
    consumers: dict[UUID, list[Event]] = {}
    for e in ordered:
        for c in e.caused_by_event_ids:
            consumers.setdefault(c, []).append(e)
    for e in ordered:
        if e.event_type is EventType.MEMORY_SEARCH:
            for rank, r in enumerate((e.output_payload or {}).get("results") or [], start=1):
                if not isinstance(r, dict):
                    continue
                key = str(r.get("fact_key") or version_key.get(str(r.get("version_id")), ""))
                if not key:
                    continue
                f = fact(key)
                f.retrieved_by.append(
                    LineageUse(
                        event_id=e.event_id,
                        sequence=e.sequence,
                        agent=e.agent_name,
                        query=(e.input_payload or {}).get("query"),
                        rank=rank,
                    )
                )
                for user in consumers.get(e.event_id, []):
                    done = user.event_type is EventType.AGENT_COMPLETED
                    if done and all(x.event_id != user.event_id for x in f.consumed_by):
                        f.consumed_by.append(_ref(user))
        if e.event_type is EventType.VALIDATION_RESULT:
            for b in (e.output_payload or {}).get("blocked") or []:
                if isinstance(b, dict) and b.get("fact_key"):
                    fact(str(b["fact_key"])).blocked_by_guardrail = True
    for key, value in _final_claims(ordered).items():
        if key in facts:
            facts[key].claimed_value = value
    return RunLineage(run_id=run_id, facts=sorted(facts.values(), key=lambda f: f.fact_key))
