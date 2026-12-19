"""SQLite implementations of RunRepository, EventRepository and PricingRepository.

All SQL is parameterised; UUIDs are bound as text, never interpolated; lists and dicts are JSON.
"""

from __future__ import annotations

import builtins
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic_core import to_jsonable_python
from sqlalchemy import Engine, text

from event_store.engine import write_transaction
from shared.errors import NotFound
from shared.models import (
    Dependency,
    Event,
    FaultSpec,
    Pricing,
    RootCauseReport,
    Run,
    RunStatus,
    Saving,
    Usage,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _dumps(value: Any) -> str:
    return json.dumps(to_jsonable_python(value), ensure_ascii=False)


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


# ----------------------------------------------------------------------- runs


def _row_to_run(m: Any) -> Run:
    return Run(
        run_id=UUID(m["id"]),
        project_id=m["project_id"],
        task=m["task"],
        status=RunStatus(m["status"]),
        is_sandbox=bool(m["is_sandbox"]),
        faults=[FaultSpec.model_validate(f) for f in json.loads(m["faults"])],
        started_at=datetime.fromisoformat(m["started_at"]),
        ended_at=_dt(m["ended_at"]),
        root_cause=RootCauseReport.model_validate_json(m["root_cause"]) if m["root_cause"] else None,
        require_approval=bool(m.get("require_approval") or 0),
        awaiting_approval=bool(m.get("awaiting_approval") or 0),
        cancel_requested=bool(m.get("cancel_requested") or 0),
        heartbeat_at=_dt(m.get("heartbeat_at")),
    )


class SqlRunRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(
        self, project_id: str, task: str, faults: list[FaultSpec], is_sandbox: bool, *, require_approval: bool = False
    ) -> UUID:
        run_id = uuid4()
        with write_transaction(self._engine) as c:
            c.execute(
                text(
                    "INSERT INTO runs (id, project_id, task, status, is_sandbox, faults, started_at, require_approval) "
                    "VALUES (:id, :project_id, :task, 'running', :is_sandbox, :faults, :started_at, :require_approval)"
                ),
                {
                    "require_approval": int(require_approval),
                    "id": str(run_id),
                    "project_id": project_id,
                    "task": task,
                    "is_sandbox": int(is_sandbox),
                    "faults": _dumps(faults),
                    "started_at": _now().isoformat(),
                },
            )
        return run_id

    def get(self, run_id: UUID) -> Run | None:
        with self._engine.connect() as c:
            row = c.execute(text("SELECT * FROM runs WHERE id = :id"), {"id": str(run_id)}).mappings().first()
        return _row_to_run(row) if row else None

    def list(self, project_id: str, limit: int = 50) -> list[Run]:
        with self._engine.connect() as c:
            rows = c.execute(
                text("SELECT * FROM runs WHERE project_id = :p ORDER BY started_at DESC, rowid DESC LIMIT :limit"),
                {"p": project_id, "limit": limit},
            ).mappings()
            return [_row_to_run(r) for r in rows]

    def finish(self, run_id: UUID, status: RunStatus) -> None:
        self._update(
            run_id,
            "UPDATE runs SET status = :status, ended_at = :ended_at WHERE id = :id",
            {"status": status.value, "ended_at": _now().isoformat()},
        )

    def set_awaiting_approval(self, run_id: UUID, awaiting: bool) -> None:
        self._update(run_id, "UPDATE runs SET awaiting_approval = :a WHERE id = :id", {"a": int(awaiting)})

    def request_cancel(self, run_id: UUID) -> None:
        self._update(run_id, "UPDATE runs SET cancel_requested = 1 WHERE id = :id", {})

    def heartbeat(self, run_ids: builtins.list[UUID]) -> None:
        if not run_ids:
            return
        marks = ", ".join(f":r{i}" for i in range(len(run_ids)))
        with write_transaction(self._engine) as c:
            c.execute(
                text(f"UPDATE runs SET heartbeat_at = :now WHERE status = 'running' AND id IN ({marks})"),
                {"now": _now().isoformat(), **{f"r{i}": str(r) for i, r in enumerate(run_ids)}},
            )

    def stale_running(self, older_than: datetime) -> builtins.list[Run]:
        """Running, not paused for approval, and no sign of life since `older_than`."""
        with self._engine.connect() as c:
            rows = c.execute(
                text(
                    "SELECT * FROM runs WHERE status = 'running' AND awaiting_approval = 0 "
                    "AND coalesce(heartbeat_at, started_at) < :t ORDER BY started_at"
                ),
                {"t": older_than.isoformat()},
            ).mappings()
            return [_row_to_run(r) for r in rows]

    def reopen(self, run_id: UUID) -> None:
        """Back to running (a resumed run): clears the end time and the stale root cause."""
        self._update(
            run_id, "UPDATE runs SET status = 'running', ended_at = NULL, root_cause = NULL WHERE id = :id", {}
        )

    def set_root_cause(self, run_id: UUID, report: RootCauseReport) -> None:
        self._update(run_id, "UPDATE runs SET root_cause = :rc WHERE id = :id", {"rc": report.model_dump_json()})

    def _update(self, run_id: UUID, sql: str, params: dict[str, Any]) -> None:
        with write_transaction(self._engine) as c:
            if c.execute(text(sql), {**params, "id": str(run_id)}).rowcount == 0:
                raise NotFound(f"run {run_id} not found")


# --------------------------------------------------------------------- events

_JSON_FIELDS = ("caused_by_event_ids", "input_payload", "output_payload", "usage", "flags", "metadata")
_COLUMNS = (
    "event_id",
    "schema_version",
    "run_id",
    "project_id",
    "trace_id",
    "sequence",
    "parent_event_id",
    "caused_by_event_ids",
    "event_type",
    "status",
    "agent_name",
    "node_name",
    "started_at",
    "ended_at",
    "input_payload",
    "output_payload",
    "tool_name",
    "model_name",
    "usage",
    "error_type",
    "error_message",
    "flags",
    "is_injected",
    "metadata",
)
_INSERT = f"INSERT INTO events ({', '.join(_COLUMNS)}) VALUES ({', '.join(':' + c for c in _COLUMNS)})"


def _event_params(e: Event) -> dict[str, Any]:
    data = e.model_dump(mode="json")
    for f in _JSON_FIELDS:
        data[f] = None if data[f] is None else json.dumps(data[f], ensure_ascii=False)
    data["is_injected"] = int(e.is_injected)
    return data


def _row_to_event(m: Any) -> Event:
    data = dict(m)
    for f in _JSON_FIELDS:
        data[f] = json.loads(data[f]) if data[f] is not None else None
    data["is_injected"] = bool(data["is_injected"])
    if data["usage"] is not None:
        data["usage"] = Usage.model_validate(data["usage"])
    return Event.model_validate(data)


class SqlEventRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def append(self, event: Event) -> Event:
        """Assign the next sequence for the run and write the event and its dependency rows,
        in one `BEGIN IMMEDIATE` transaction (safe across processes)."""
        with write_transaction(self._engine) as c:
            seq: int = c.execute(
                text("SELECT coalesce(max(sequence), 0) + 1 FROM events WHERE run_id = :r"), {"r": str(event.run_id)}
            ).scalar_one()
            stored = event.model_copy(update={"sequence": int(seq)})
            c.execute(text(_INSERT), _event_params(stored))
            deps = [(stored.parent_event_id, "parent")] if stored.parent_event_id else []
            deps += [(d, "consumed") for d in stored.caused_by_event_ids]
            for depends_on, kind in deps:
                c.execute(
                    text(
                        "INSERT OR IGNORE INTO event_dependencies (event_id, depends_on_event_id, kind) "
                        "VALUES (:e, :d, :k)"
                    ),
                    {"e": str(stored.event_id), "d": str(depends_on), "k": kind},
                )
        return stored

    def list(self, run_id: UUID, after_sequence: int | None = None) -> list[Event]:
        with self._engine.connect() as c:
            rows = c.execute(
                text("SELECT * FROM events WHERE run_id = :r AND sequence > :after ORDER BY sequence"),
                {"r": str(run_id), "after": after_sequence or 0},
            ).mappings()
            return [_row_to_event(r) for r in rows]

    def get(self, event_id: UUID) -> Event | None:
        with self._engine.connect() as c:
            row = c.execute(text("SELECT * FROM events WHERE event_id = :e"), {"e": str(event_id)}).mappings().first()
        return _row_to_event(row) if row else None

    def dependencies(self, run_id: UUID) -> builtins.list[Dependency]:
        with self._engine.connect() as c:
            rows = c.execute(
                text(
                    "SELECT d.event_id, d.depends_on_event_id, d.kind FROM event_dependencies d "
                    "JOIN events e ON e.event_id = d.event_id WHERE e.run_id = :r "
                    "ORDER BY e.sequence, d.kind, d.depends_on_event_id"
                ),
                {"r": str(run_id)},
            ).mappings()
            return [Dependency.model_validate(dict(r)) for r in rows]

    def add_flag(self, event_id: UUID, flag: str, reason: str) -> Event:
        with write_transaction(self._engine) as c:
            row = c.execute(text("SELECT * FROM events WHERE event_id = :e"), {"e": str(event_id)}).mappings().first()
            if row is None:
                raise NotFound(f"event {event_id} not found")
            event = _row_to_event(row)
            flags = event.flags if flag in event.flags else [*event.flags, flag]
            notes = [*event.metadata.get("flag_notes", []), {"flag": flag, "reason": reason, "at": _now().isoformat()}]
            updated = event.model_copy(update={"flags": flags, "metadata": {**event.metadata, "flag_notes": notes}})
            c.execute(
                text("UPDATE events SET flags = :flags, metadata = :metadata WHERE event_id = :e"),
                {"flags": json.dumps(flags), "metadata": _dumps(updated.metadata), "e": str(event_id)},
            )
        return updated


# -------------------------------------------------------------------- pricing


class SqlPricingRepository:
    """Exact model-name lookup only: a price is never guessed from a similar name."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, model_name: str) -> Pricing | None:
        with self._engine.connect() as c:
            row = c.execute(text("SELECT * FROM pricing WHERE model_name = :m"), {"m": model_name}).mappings().first()
        return Pricing.model_validate(dict(row)) if row else None

    def upsert(self, pricing: Pricing) -> None:
        with write_transaction(self._engine) as c:
            c.execute(
                text(
                    "INSERT INTO pricing (model_name, input_usd_per_1m, output_usd_per_1m, version, effective_date, "
                    "source_url) VALUES (:model_name, :input_usd_per_1m, :output_usd_per_1m, :version, "
                    ":effective_date, :source_url) ON CONFLICT (model_name) DO UPDATE SET "
                    "input_usd_per_1m = excluded.input_usd_per_1m, output_usd_per_1m = excluded.output_usd_per_1m, "
                    "version = excluded.version, effective_date = excluded.effective_date, "
                    "source_url = excluded.source_url"
                ),
                pricing.model_dump(),
            )


class SqlSavingsRepository:
    """ADR 0006: recorded savings (replay served instead of a re-run; resume instead of a repeat)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, saving: Saving) -> None:
        with write_transaction(self._engine) as c:
            c.execute(
                text(
                    "INSERT INTO savings (id, project_id, run_id, kind, tokens, cost_usd, created_at) "
                    "VALUES (:id, :p, :r, :k, :t, :c, :at)"
                ),
                {
                    "id": str(saving.id),
                    "p": saving.project_id,
                    "r": str(saving.run_id),
                    "k": saving.kind,
                    "t": saving.tokens,
                    "c": saving.cost_usd,
                    "at": saving.created_at.isoformat(),
                },
            )

    @staticmethod
    def _row(m: Any) -> Saving:
        return Saving(
            id=UUID(m["id"]),
            project_id=m["project_id"],
            run_id=UUID(m["run_id"]),
            kind=m["kind"],
            tokens=int(m["tokens"]),
            cost_usd=m["cost_usd"],
            created_at=datetime.fromisoformat(m["created_at"]),
        )

    def last(self, run_id: UUID, kind: str) -> Saving | None:
        with self._engine.connect() as c:
            m = (
                c.execute(
                    text("SELECT * FROM savings WHERE run_id = :r AND kind = :k ORDER BY created_at DESC LIMIT 1"),
                    {"r": str(run_id), "k": kind},
                )
                .mappings()
                .first()
            )
        return self._row(m) if m is not None else None

    def since(self, project_id: str, since: datetime) -> builtins.list[Saving]:
        with self._engine.connect() as c:
            rows = c.execute(
                text("SELECT * FROM savings WHERE project_id = :p AND created_at >= :s ORDER BY created_at"),
                {"p": project_id, "s": since.isoformat()},
            ).mappings()
            return [self._row(m) for m in rows]
