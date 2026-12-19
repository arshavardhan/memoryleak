"""Observability: trace context, recorders, spans and the LangGraph node/tool decorators.

The contract's event linking rules (section 7) are implemented once, here. Signatures beyond the
contract are recorded in docs/adr/0002-agent-runtime-tracing-extensions.md.
"""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, ParamSpec, TypeVar
from uuid import UUID, uuid4

from pydantic_core import to_jsonable_python

from shared.models import Dependency, Event, EventStatus, EventType, RunStatus, Usage
from shared.ports import EventRecorder, EventRepository
from shared.redaction import redact

P = ParamSpec("P")
R = TypeVar("R")

MAX_PAYLOAD_CHARS = 20000


def _now() -> datetime:
    return datetime.now(UTC)


def prepare_event(event: Event, max_chars: int = MAX_PAYLOAD_CHARS) -> Event:
    """JSON-safe, redacted, size-limited payloads: every recorder calls this before storing."""

    def clean(value: Any) -> Any:
        return None if value is None else redact(to_jsonable_python(value), max_chars)

    return event.model_copy(
        update={
            "input_payload": clean(event.input_payload),
            "output_payload": clean(event.output_payload),
            "metadata": clean(event.metadata) or {},
            "error_message": clean(event.error_message),
        }
    )


# ------------------------------------------------------------------- recorders


class RepositoryRecorder:
    """The production recorder: redact, then `EventRepository.append` (assigns the sequence)."""

    def __init__(self, events: EventRepository, max_chars: int = MAX_PAYLOAD_CHARS) -> None:
        self._events = events
        self._max_chars = max_chars

    def record(self, event: Event) -> Event:
        return self._events.append(prepare_event(event, self._max_chars))


class NoOpRecorder:
    """Records nothing (instrumented code running outside MEMORY LEAK)."""

    def record(self, event: Event) -> Event:
        return event


class InMemoryRecorder:
    """EventRecorder that keeps events in memory (tests, fakes, fixtures)."""

    def __init__(self, max_chars: int = MAX_PAYLOAD_CHARS) -> None:
        self._lock = threading.Lock()
        self._events: list[Event] = []
        self._next: dict[UUID, int] = {}
        self._max_chars = max_chars

    def record(self, event: Event) -> Event:
        with self._lock:
            seq = self._next.get(event.run_id, 1)
            self._next[event.run_id] = seq + 1
            stored = prepare_event(event, self._max_chars).model_copy(update={"sequence": seq})
            self._events.append(stored)
            return stored

    def events(self, run_id: UUID | None = None) -> list[Event]:
        return [e for e in self._events if run_id is None or e.run_id == run_id]

    def dependencies(self, run_id: UUID | None = None) -> list[Dependency]:
        deps: list[Dependency] = []
        for e in self.events(run_id):
            if e.parent_event_id is not None:
                deps.append(Dependency(event_id=e.event_id, depends_on_event_id=e.parent_event_id, kind="parent"))
            for c in e.caused_by_event_ids:
                deps.append(Dependency(event_id=e.event_id, depends_on_event_id=c, kind="consumed"))
        return deps


_default_recorder: EventRecorder = InMemoryRecorder()


def get_recorder() -> EventRecorder:
    return _default_recorder


def set_recorder(recorder: EventRecorder) -> None:
    global _default_recorder
    _default_recorder = recorder


# ------------------------------------------------------------------- context


@dataclass
class _AgentFrame:
    agent_name: str
    started_id: UUID
    completed_id: UUID
    node_name: str = ""
    tags: dict[str, Any] = field(default_factory=dict)  # step, attempt: stamped on every event inside
    consumed: list[UUID] = field(default_factory=list)
    injected: dict[str, Any] | None = None
    pending_next_span: dict[str, Any] | None = None
    last_ids: dict[EventType, UUID] = field(default_factory=dict)


# Agent and span stacks live in context variables, not on the shared TraceContext, so nodes that
# LangGraph runs in parallel (Send fan-out, each in its own copied context) never see each other's.
_FRAMES: ContextVar[tuple[_AgentFrame, ...]] = ContextVar("memoryleak_frames", default=())
_SPANS: ContextVar[tuple[Span, ...]] = ContextVar("memoryleak_spans", default=())
_RECOVERY: ContextVar[str | None] = ContextVar("memoryleak_recovery", default=None)


@contextmanager
def recoverable(by: str) -> Iterator[None]:
    """A span that fails inside this block will be retried another way (e.g. by a fallback model):
    it is recorded with `metadata.recovered_by`, and root cause does not blame it when the retry
    succeeds (if the retry fails, that later failure is the one blamed)."""
    token = _RECOVERY.set(by)
    try:
        yield
    finally:
        _RECOVERY.reset(token)


INTERRUPT_TYPES = frozenset({"GraphInterrupt", "NodeInterrupt", "Interrupt"})


@dataclass
class TraceContext:
    run_id: UUID
    project_id: str
    trace_id: UUID
    recorder: EventRecorder
    run_event_id: UUID
    last_failed_event_id: UUID | None = None
    _last_ids: dict[EventType, UUID] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def current_agent(self) -> _AgentFrame | None:
        frames = _FRAMES.get()
        return frames[-1] if frames else None

    def emit(self, event: Event) -> Event:
        stored = self.recorder.record(event)
        frame = self.current_agent
        with self._lock:
            self._last_ids[stored.event_type] = stored.event_id
            if frame is not None:
                frame.last_ids[stored.event_type] = stored.event_id
            if stored.status is EventStatus.FAILED and stored.event_type is not EventType.RUN_COMPLETED:
                self.last_failed_event_id = stored.event_id
        return stored

    def new_event(self, event_type: EventType, status: EventStatus, **fields: Any) -> Event:
        frame = self.current_agent
        base: dict[str, Any] = {
            "event_id": uuid4(),
            "run_id": self.run_id,
            "project_id": self.project_id,
            "trace_id": self.trace_id,
            "event_type": event_type,
            "status": status,
            "started_at": _now(),
            "agent_name": frame.agent_name if frame else None,
            "node_name": (frame.node_name or frame.agent_name) if frame else None,
            "parent_event_id": frame.started_id if frame else self.run_event_id,
        }
        base.update(fields)
        if frame is not None and frame.tags:
            base["metadata"] = {**frame.tags, **(base.get("metadata") or {})}
        return Event(**base)


_CTX: ContextVar[TraceContext | None] = ContextVar("memoryleak_trace", default=None)


def current_context() -> TraceContext | None:
    return _CTX.get()


def trace_config(ctx: TraceContext) -> dict[str, Any]:
    return {"configurable": {"trace": ctx}}


def start_run(
    run_id: UUID,
    project_id: str,
    *,
    input: dict[str, Any] | None = None,
    recorder: EventRecorder | None = None,
) -> TraceContext:
    run_event_id = uuid4()
    ctx = TraceContext(
        run_id=run_id,
        project_id=project_id,
        trace_id=uuid4(),
        recorder=recorder or get_recorder(),
        run_event_id=run_event_id,
    )
    _CTX.set(ctx)
    ctx.emit(
        Event(
            event_id=run_event_id,
            run_id=run_id,
            project_id=project_id,
            trace_id=ctx.trace_id,
            event_type=EventType.RUN_STARTED,
            status=EventStatus.STARTED,
            started_at=_now(),
            input_payload=input,
        )
    )
    return ctx


def resume_run(
    run_id: UUID,
    project_id: str,
    *,
    run_event_id: UUID,
    trace_id: UUID,
    recorder: EventRecorder | None = None,
) -> TraceContext:
    """Continue recording an existing run (after a human approval or a crash). Records nothing itself:
    new events attach to the run's original `run_started`."""
    ctx = TraceContext(
        run_id=run_id,
        project_id=project_id,
        trace_id=trace_id,
        recorder=recorder or get_recorder(),
        run_event_id=run_event_id,
    )
    _CTX.set(ctx)
    return ctx


RESUMED = "resumed"


def record_resume(ctx: TraceContext, reason: str, detail: Mapping[str, Any]) -> Event:
    """Mark where a resumed run continues: an empty state_update with metadata `resumed` = reason.
    Failures recorded before the latest marker were recovered by the resume."""
    return ctx.emit(
        ctx.new_event(
            EventType.STATE_UPDATE,
            EventStatus.SUCCEEDED,
            output_payload={},
            ended_at=_now(),
            metadata={RESUMED: reason, **dict(detail)},
        )
    )


def finish_run(ctx: TraceContext, status: RunStatus, output: dict[str, Any] | None = None) -> Event:
    event = ctx.emit(
        Event(
            event_id=uuid4(),
            run_id=ctx.run_id,
            project_id=ctx.project_id,
            trace_id=ctx.trace_id,
            parent_event_id=ctx.run_event_id,
            event_type=EventType.RUN_COMPLETED,
            status=EventStatus.SUCCEEDED if status is RunStatus.SUCCEEDED else EventStatus.FAILED,
            started_at=_now(),
            ended_at=_now(),
            output_payload=output,
        )
    )
    _CTX.set(None)
    return event


def record_error(ctx: TraceContext, exc: BaseException) -> Event:
    """Record an `error` event for a crash, linked to the last failed event (if any)."""
    caused = [ctx.last_failed_event_id] if ctx.last_failed_event_id else []
    return ctx.emit(
        Event(
            event_id=uuid4(),
            run_id=ctx.run_id,
            project_id=ctx.project_id,
            trace_id=ctx.trace_id,
            parent_event_id=ctx.run_event_id,
            caused_by_event_ids=caused,
            event_type=EventType.ERROR,
            status=EventStatus.FAILED,
            started_at=_now(),
            ended_at=_now(),
            error_type=type(exc).__name__,
            error_message=str(exc),
            flags=list(getattr(exc, "event_flags", ())),
        )
    )


# ---------------------------------------------------------------------- spans


class Span:
    """Handle yielded by `span()`. Inactive (records nothing) without a trace context."""

    def __init__(self, ctx: TraceContext | None, event_type: EventType, **fields: Any) -> None:
        self._ctx = ctx
        self.event_type = event_type
        self.event_id: UUID | None = uuid4() if ctx else None
        self.fields = fields
        self.output: dict[str, Any] | None = None
        self.usage: Usage | None = None
        self.flags: list[str] = []
        self.caused_by: list[UUID] = []
        self.metadata: dict[str, Any] = {}
        self.status = EventStatus.SUCCEEDED
        self.is_injected = False
        self.error_type: str | None = None
        self.error_message: str | None = None

    @property
    def active(self) -> bool:
        return self._ctx is not None

    def set_output(self, output: dict[str, Any]) -> None:
        self.output = output

    def set_usage(self, usage: Usage | None) -> None:
        self.usage = usage

    def set_model(self, model_name: str) -> None:
        self.fields["model_name"] = model_name

    def add_flag(self, flag: str) -> None:
        if flag not in self.flags:
            self.flags.append(flag)

    def add_caused_by(self, ids: Iterable[UUID]) -> None:
        for i in ids:
            if i not in self.caused_by:
                self.caused_by.append(i)

    def update_metadata(self, **values: Any) -> None:
        self.metadata.update(values)

    def mark_injected(self, metadata: Mapping[str, Any]) -> None:
        self.is_injected = True
        self.add_flag("injected")
        self.metadata.update(metadata)

    def flag(self, *flags: str) -> None:
        """Mark the span FLAGGED (needs attention, not a failure) unless it already failed."""
        if self.status is not EventStatus.FAILED:
            self.status = EventStatus.FLAGGED
        for f in flags:
            self.add_flag(f)

    def fail(self, error_type: str, message: str, flags: Iterable[str] = ()) -> None:
        self.status = EventStatus.FAILED
        self.error_type, self.error_message = error_type, message
        for f in flags:
            self.add_flag(f)

    def _to_event(self, started_at: datetime) -> Event:
        assert self._ctx is not None and self.event_id is not None
        return self._ctx.new_event(
            self.event_type,
            self.status,
            event_id=self.event_id,
            started_at=started_at,
            ended_at=_now(),
            input_payload=self.fields.pop("input", None),
            output_payload=self.output,
            usage=self.usage,
            flags=list(self.flags),
            caused_by_event_ids=list(self.caused_by),
            metadata=dict(self.metadata),
            is_injected=self.is_injected,
            error_type=self.error_type,
            error_message=self.error_message,
            **self.fields,
        )


@contextmanager
def span(
    event_type: EventType,
    *,
    input: dict[str, Any] | None = None,
    tool_name: str | None = None,
    model_name: str | None = None,
    caused_by: Iterable[UUID] = (),
    metadata: dict[str, Any] | None = None,
) -> Iterator[Span]:
    ctx = current_context()
    sp = Span(ctx, event_type, input=input, tool_name=tool_name, model_name=model_name)
    sp.add_caused_by(caused_by)
    sp.metadata.update(metadata or {})
    if ctx is None:
        yield sp
        return
    frame = ctx.current_agent
    if frame is not None and frame.pending_next_span is not None and event_type is not EventType.INJECTED_FAULT:
        sp.mark_injected(frame.pending_next_span)
        frame.pending_next_span = None
    started = _now()
    token = _SPANS.set((*_SPANS.get(), sp))
    try:
        yield sp
    except BaseException as exc:
        sp.fail(type(exc).__name__, str(exc), getattr(exc, "event_flags", ()))
        if (by := _RECOVERY.get()) is not None:
            sp.update_metadata(recovered_by=by)
        raise
    finally:
        _SPANS.reset(token)
        ctx.emit(sp._to_event(started))


def note_consumed(event_ids: Iterable[UUID | None]) -> None:
    ctx = current_context()
    frame = ctx.current_agent if ctx else None
    if frame is None:
        return
    for i in event_ids:
        if i is not None and i not in frame.consumed:
            frame.consumed.append(i)


def last_event_id(event_type: EventType) -> UUID | None:
    """Most recent event of this type recorded by the current agent (or, outside agents, the run)."""
    ctx = current_context()
    if ctx is None:
        return None
    frame = ctx.current_agent
    return frame.last_ids.get(event_type) if frame is not None else ctx._last_ids.get(event_type)


def mark_injected(metadata: Mapping[str, Any], *, target: Literal["current", "next_span"] = "current") -> None:
    """Mark the altered step injected.

    current: the innermost open span, or (outside spans) this agent's state_update and
    agent_completed. next_span: the next span this agent opens (e.g. the memory_save of a
    poisoned fact).
    """
    ctx = current_context()
    if ctx is None:
        return
    frame = ctx.current_agent
    if target == "next_span":
        if frame is not None:
            frame.pending_next_span = dict(metadata)
        return
    spans = _SPANS.get()
    if spans:
        spans[-1].mark_injected(metadata)
    elif frame is not None:
        frame.injected = {**(frame.injected or {}), **metadata}


# ------------------------------------------------------------------ decorators


def merge_provenance(left: Mapping[str, Any] | None, right: Mapping[str, Any] | None) -> dict[str, Any]:
    """LangGraph reducer for `_provenance`: field -> producing event id (str), or a list of ids
    for fields written by several parallel nodes (append-merged fields)."""
    out: dict[str, Any] = dict(left or {})
    for key, value in (right or {}).items():
        old = out.get(key)
        if isinstance(value, list):
            base = old if isinstance(old, list) else []
            out[key] = [*base, *(v for v in value if v not in base)]
        else:
            out[key] = value
    return out


def _provenance_ids(value: Any) -> list[UUID]:
    if isinstance(value, list):
        return [UUID(v) for v in value]
    return [UUID(value)] if value else []


def is_interrupt(exc: BaseException) -> bool:
    """LangGraph's human-in-the-loop pause (`interrupt()`), recognised by name so this layer does
    not import langgraph."""
    return any(t.__name__ in INTERRUPT_TYPES for t in type(exc).__mro__)


def traced_node(
    agent_name: str,
    *,
    reads: Iterable[str] | None = None,
    writes: Iterable[str] = (),
    node_name: str | None = None,
    step: str | None = None,
    counts_attempt: bool = False,
    merge: Mapping[str, str] | None = None,
) -> Callable[[Callable[[Mapping[str, Any]], dict[str, Any]]], Callable[..., dict[str, Any]]]:
    """Wrap a LangGraph node: agent_started → spans → state_update → agent_completed.

    `reads` narrows which `_provenance` fields become the agent_started's caused_by (default: all).
    `writes` names fields this node is responsible for even when the update omits them.
    `step`/`counts_attempt`: the node belongs to a retryable step; a counting node bumps
    `attempts[step]`, and every event recorded inside carries `metadata.step` and `metadata.attempt`.
    `merge` declares fields LangGraph merges with a reducer ("append" lists, "merge" dicts); it is
    recorded on the state_update so replay rebuilds state the same way.
    An `interrupt()` inside the node is recorded as a flagged `awaiting_approval` completion, not a failure.
    """
    read_fields = tuple(reads) if reads is not None else None
    write_fields = tuple(writes)
    merge_rules = dict(merge or {})
    if counts_attempt:
        merge_rules.setdefault("attempts", "merge")

    def decorate(fn: Callable[[Mapping[str, Any]], dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        @functools.wraps(fn)
        def wrapper(state: Mapping[str, Any], config: Mapping[str, Any] | None = None) -> dict[str, Any]:
            ctx = current_context()
            token = None
            if ctx is None and config is not None:
                ctx = (config.get("configurable") or {}).get("trace")
                if ctx is not None:
                    token = _CTX.set(ctx)
            if ctx is None:
                return fn(state)
            provenance: Mapping[str, Any] = state.get("_provenance") or {}
            fields = read_fields if read_fields is not None else tuple(provenance)
            caused: list[UUID] = []
            for f in fields:
                for pid in _provenance_ids(provenance.get(f)):
                    if pid not in caused:
                        caused.append(pid)
            visible = {
                k: v
                for k, v in state.items()
                if not k.startswith("_") and (read_fields is None or k in read_fields or k == "task")
            }
            tags: dict[str, Any] = {}
            attempt = 0
            if step is not None:
                done = int((state.get("attempts") or {}).get(step, 0))
                attempt = done + 1 if counts_attempt else max(done, 1)
                tags = {"step": step, "attempt": attempt}
            frame = _AgentFrame(
                agent_name, started_id=uuid4(), completed_id=uuid4(), node_name=node_name or agent_name, tags=tags
            )
            frames_token = _FRAMES.set((*_FRAMES.get(), frame))
            started_at = _now()
            try:
                ctx.emit(
                    ctx.new_event(
                        EventType.AGENT_STARTED,
                        EventStatus.STARTED,
                        event_id=frame.started_id,
                        parent_event_id=ctx.run_event_id,
                        caused_by_event_ids=caused,
                        input_payload={"state": visible},
                        started_at=started_at,
                    )
                )
                try:
                    update = dict(fn(state))
                except BaseException as exc:
                    paused = is_interrupt(exc)
                    ctx.emit(
                        ctx.new_event(
                            EventType.AGENT_COMPLETED,
                            EventStatus.FLAGGED if paused else EventStatus.FAILED,
                            event_id=frame.completed_id,
                            caused_by_event_ids=list(frame.consumed),
                            started_at=started_at,
                            ended_at=_now(),
                            error_type=None if paused else type(exc).__name__,
                            error_message=None if paused else str(exc),
                            flags=["awaiting_approval"] if paused else list(getattr(exc, "event_flags", ())),
                            metadata={"awaiting_approval": True} if paused else {},
                        )
                    )
                    raise
                if counts_attempt and step is not None:
                    update["attempts"] = {step: attempt}
                injected = frame.injected
                metadata: dict[str, Any] = dict(injected or {})
                if merge_rules:
                    metadata["merge"] = {k: v for k, v in merge_rules.items() if k in update}
                ctx.emit(
                    ctx.new_event(
                        EventType.STATE_UPDATE,
                        EventStatus.SUCCEEDED,
                        output_payload=update,
                        ended_at=_now(),
                        is_injected=injected is not None,
                        flags=["injected"] if injected else [],
                        metadata=metadata,
                    )
                )
                ctx.emit(
                    ctx.new_event(
                        EventType.AGENT_COMPLETED,
                        EventStatus.SUCCEEDED,
                        event_id=frame.completed_id,
                        caused_by_event_ids=list(frame.consumed),
                        started_at=started_at,
                        ended_at=_now(),
                        output_payload={"updated_fields": sorted(update)},
                        is_injected=injected is not None,
                        flags=["injected"] if injected else [],
                        metadata=dict(injected or {}),
                    )
                )
            finally:
                _FRAMES.reset(frames_token)
                if token is not None:
                    _CTX.reset(token)
            produced = str(frame.completed_id)
            delta: dict[str, Any] = {}
            for key in set(update) | set(write_fields):
                delta[key] = [produced] if merge_rules.get(key) == "append" else produced
            return {**update, "_provenance": delta}

        return wrapper

    return decorate


def traced_tool(tool_name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def decorate(fn: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            with span(EventType.TOOL_CALL, tool_name=tool_name, input={"args": list(args), "kwargs": kwargs}) as sp:
                try:
                    result = fn(*args, **kwargs)
                except Exception:
                    sp.add_flag("tool_exception")
                    raise
                sp.set_output({"result": result})
                return result

        return wrapper

    return decorate


__all__ = [
    "InMemoryRecorder",
    "NoOpRecorder",
    "RepositoryRecorder",
    "Span",
    "TraceContext",
    "current_context",
    "finish_run",
    "get_recorder",
    "last_event_id",
    "mark_injected",
    "note_consumed",
    "prepare_event",
    "record_error",
    "set_recorder",
    "span",
    "start_run",
    "trace_config",
    "traced_node",
    "traced_tool",
]
