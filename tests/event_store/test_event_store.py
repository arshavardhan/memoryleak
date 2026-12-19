from __future__ import annotations

import multiprocessing as mp
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from event_store import (
    SqlEventRepository,
    SqlPricingRepository,
    SqlRunRepository,
    build_engine,
    current_revision,
    head_revision,
    load_pricing,
    migrate,
)
from shared.errors import NotFound
from shared.models import (
    Event,
    EventStatus,
    EventType,
    FaultKind,
    FaultSpec,
    Pricing,
    RootCauseReport,
    RunStatus,
    Usage,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def engine(tmp_path: Path) -> Any:
    eng = build_engine(tmp_path / "ml.db")
    migrate(eng, 16)
    yield eng
    eng.dispose()


def ev(run_id: UUID, **kw: Any) -> Event:
    base: dict[str, Any] = dict(
        event_id=uuid4(),
        run_id=run_id,
        project_id="demo",
        trace_id=uuid4(),
        event_type=EventType.TOOL_CALL,
        status=EventStatus.SUCCEEDED,
        started_at=datetime.now(UTC),
    )
    return Event(**{**base, **kw})


def test_migrations_from_empty_create_every_table(engine: Any) -> None:
    assert current_revision(engine) == head_revision() == "0004"
    with engine.connect() as c:
        names = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        mode = c.exec_driver_sql("PRAGMA journal_mode").scalar()
        fks = c.exec_driver_sql("PRAGMA foreign_keys").scalar()
    expected = {
        "runs",
        "events",
        "event_dependencies",
        "pricing",
        "memory_facts",
        "memory_fact_versions",
        "memory_vectors",
        "memory_fts",
        "memory_activities",
    }
    assert expected <= names
    assert (mode, fks) == ("wal", 1)
    migrate(engine, 16)  # idempotent


def test_run_lifecycle(engine: Any) -> None:
    runs = SqlRunRepository(engine)
    faults = [FaultSpec(kind=FaultKind.MEMORY_POISON, target_agent="research")]
    rid = runs.create("demo", "task", faults, True)
    run = runs.get(rid)
    assert run is not None and run.status is RunStatus.RUNNING and run.faults == faults and run.is_sandbox
    report = RootCauseReport(
        run_id=rid,
        root_cause_event_id=None,
        confidence="none",
        reason="r",
        evidence=[],
        affected_event_ids=[],
        impact_path=[],
    )
    runs.finish(rid, RunStatus.FAILED)
    runs.set_root_cause(rid, report)
    run = runs.get(rid)
    assert run is not None and run.status is RunStatus.FAILED and run.ended_at and run.root_cause == report
    other = runs.create("demo", "second", [], False)
    assert [r.run_id for r in runs.list("demo")] == [other, rid]
    assert runs.list("other") == [] and runs.get(uuid4()) is None
    with pytest.raises(NotFound):
        runs.finish(uuid4(), RunStatus.FAILED)


def test_append_orders_and_round_trips(engine: Any) -> None:
    rid = SqlRunRepository(engine).create("demo", "t", [], False)
    events = SqlEventRepository(engine)
    parent = events.append(ev(rid, event_type=EventType.AGENT_STARTED, status=EventStatus.STARTED))
    child = events.append(
        ev(
            rid,
            parent_event_id=parent.event_id,
            caused_by_event_ids=[parent.event_id],
            usage=Usage(input_tokens=3),
            input_payload={"q": [1, {"a": "b"}]},
            flags=["x"],
            is_injected=True,
            metadata={"m": 1},
        )
    )
    assert (parent.sequence, child.sequence) == (1, 2)
    listed = events.list(rid)
    assert listed == [parent, child]
    assert events.list(rid, after_sequence=1) == [child]
    got = events.get(child.event_id)
    assert got == child and got.usage == Usage(input_tokens=3) and got.usage.output_tokens is None
    deps = {(d.event_id, d.depends_on_event_id, d.kind) for d in events.dependencies(rid)}
    assert deps == {(child.event_id, parent.event_id, "parent"), (child.event_id, parent.event_id, "consumed")}


def test_sequences_are_per_run(engine: Any) -> None:
    runs, events = SqlRunRepository(engine), SqlEventRepository(engine)
    a, b = runs.create("demo", "a", [], False), runs.create("demo", "b", [], False)
    assert [events.append(ev(a)).sequence, events.append(ev(b)).sequence, events.append(ev(a)).sequence] == [1, 1, 2]


def test_event_for_unknown_run_is_rejected(engine: Any) -> None:
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        SqlEventRepository(engine).append(ev(uuid4()))


def test_add_flag(engine: Any) -> None:
    rid = SqlRunRepository(engine).create("demo", "t", [], False)
    events = SqlEventRepository(engine)
    e = events.append(ev(rid))
    flagged = events.add_flag(e.event_id, "manual", "looks wrong")
    again = events.add_flag(e.event_id, "manual", "still wrong")
    assert flagged.flags == ["manual"] and again.flags == ["manual"]
    stored = events.get(e.event_id)
    assert stored is not None and [n["reason"] for n in stored.metadata["flag_notes"]] == ["looks wrong", "still wrong"]
    with pytest.raises(NotFound):
        events.add_flag(uuid4(), "manual", "x")


def test_pricing_exact_lookup_only(engine: Any) -> None:
    repo = SqlPricingRepository(engine)
    p = Pricing(
        model_name="gpt-4o-mini",
        input_usd_per_1m=0.15,
        output_usd_per_1m=0.6,
        version="v1",
        effective_date="2026-12-19",
        source_url="https://example.invalid",
    )
    repo.upsert(p)
    assert repo.get("gpt-4o-mini") == p
    assert repo.get("gpt-4o-mini-2024-07-18") is None


def test_pricing_file_skips_incomplete_entries(tmp_path: Path) -> None:
    f = tmp_path / "pricing.yaml"
    f.write_text(
        "models:\n  a:\n    input_usd_per_1m: 1\n    output_usd_per_1m: 2\n    version: v\n    effective_date: d\n"
        "    source_url: u\n  b:\n    input_usd_per_1m:\n"
    )
    assert [p.model_name for p in load_pricing(f)] == ["a"]
    assert load_pricing(ROOT / "pricing.yaml") == []  # shipped empty: never guessed


def _writer(db: str, run_id: str, n: int, barrier: Any) -> None:
    sys.path[:0] = [str(ROOT / "packages")]
    from event_store import SqlEventRepository, build_engine

    repo = SqlEventRepository(build_engine(db))
    barrier.wait()
    for _ in range(n):
        repo.append(ev(UUID(run_id)))


def test_unique_sequences_under_two_concurrent_writer_processes(tmp_path: Path) -> None:
    db = tmp_path / "ml.db"
    eng = build_engine(db)
    migrate(eng, 16)
    rid = SqlRunRepository(eng).create("demo", "t", [], False)
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    env_path = os.pathsep.join([str(ROOT / "packages"), os.environ.get("PYTHONPATH", "")])
    os.environ["PYTHONPATH"] = env_path
    procs = [ctx.Process(target=_writer, args=(str(db), str(rid), 60, barrier)) for _ in range(2)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    seqs = [e.sequence for e in SqlEventRepository(eng).list(rid)]
    assert seqs == list(range(1, 121))


def test_upgrade_from_0001_keeps_existing_runs(tmp_path: Any) -> None:
    from alembic import command

    from event_store import build_engine
    from event_store.engine import write_transaction
    from event_store.migrate import _config

    engine = build_engine(str(tmp_path / "old.db"))
    cfg = _config(16)
    with write_transaction(engine) as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0001")
    with write_transaction(engine) as c:
        c.execute(
            text(
                "INSERT INTO runs (id, project_id, task, status, is_sandbox, faults, started_at) "
                "VALUES ('00000000-0000-0000-0000-000000000001', 'demo', 'old task', 'succeeded', 0, '[]', "
                "'2026-12-01T00:00:00+00:00')"
            )
        )
    migrate(engine, 16)
    assert current_revision(engine) == "0004"
    run = SqlRunRepository(engine).get(UUID("00000000-0000-0000-0000-000000000001"))
    assert run is not None and run.task == "old task" and not run.require_approval and not run.awaiting_approval
    engine.dispose()
