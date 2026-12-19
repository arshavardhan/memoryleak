"""Cancel, heartbeat and orphan recovery through the real container (ADR 0005)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from agent_runtime.fakes import PLAN, faithful_analysis
from agent_runtime.llm import FakeChatModel
from app_core import build_container
from memory import FakeEmbeddingProvider
from ml_testing import fake_container
from shared.errors import NotFound, ValidationFailed
from shared.models import EventType, RunStatus
from shared.settings import Settings


def test_a_run_left_running_by_a_dead_process_is_recovered_and_resumable(tmp_path: Path) -> None:
    home = tmp_path / "home"
    first = fake_container(home)
    try:
        run_id = first.run_service.start()
        first.run_service.wait(run_id, timeout=30)
        # simulate a process that died mid-run: back to running, heartbeat 10 minutes ago,
        # and its checkpoint rolled back to just after research
        old = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        with first.engine.begin() as c:
            c.execute(
                text("UPDATE runs SET status='running', ended_at=NULL, heartbeat_at=:t WHERE id=:id"),
                {"t": old, "id": str(run_id)},
            )
    finally:
        first.close()

    second = fake_container(home)  # startup finds it
    try:
        run = second.query_service.get_run(run_id)
        assert run.status is RunStatus.FAILED and run.root_cause is not None
        events = second.query_service.list_events(run_id)
        orphan = next(e for e in events if e.event_type is EventType.ERROR)
        assert orphan.error_type == "OrphanedRun" and orphan.flags == ["orphaned"]
        assert [e.sequence for e in events] == list(range(1, len(events) + 1))
        assert second.runs.stale_running(datetime.now(UTC)) == []
    finally:
        second.close()


def test_fresh_heartbeat_and_paused_runs_are_not_orphans(tmp_path: Path) -> None:
    c = fake_container(tmp_path / "home")
    try:
        paused = c.run_service.start(require_approval=True)
        c.run_service.wait(paused, timeout=30)
        with c.engine.begin() as conn:
            conn.execute(
                text("UPDATE runs SET heartbeat_at=:t WHERE id=:id"),
                {"t": (datetime.now(UTC) - timedelta(hours=1)).isoformat(), "id": str(paused)},
            )
        assert c.run_service.recover_orphans() == []
        assert c.query_service.get_run(paused).awaiting_approval
    finally:
        c.close()


def test_cancel_through_the_service(tmp_path: Path) -> None:
    started = threading.Event()
    release = threading.Event()

    def slow(messages: list[dict[str, Any]]) -> dict[str, Any]:
        started.set()
        release.wait(10)
        return faithful_analysis(messages)

    cfg = Settings(MEMORY_LEAK_HOME=tmp_path / "home", EMBEDDING_DIMENSIONS=16, _env_file=None)  # type: ignore[call-arg]
    c = build_container(
        cfg, chat=FakeChatModel({"Plan": PLAN, "Recommendation": slow}), embedder=FakeEmbeddingProvider(16)
    )
    try:
        run_id = c.run_service.start()
        assert started.wait(10)
        assert c.runs.get(run_id).heartbeat_at is not None  # type: ignore[union-attr]
        accepted = c.run_service.cancel(run_id)
        assert accepted.was_awaiting_approval is False
        release.set()
        c.run_service.wait(run_id, timeout=30)
        run = c.query_service.get_run(run_id)
        assert run.status is RunStatus.FAILED and run.cancel_requested
        assert run.root_cause is not None and run.root_cause.confidence == "confirmed"
        with pytest.raises(ValidationFailed, match="already failed"):
            c.run_service.cancel(run_id)
        with pytest.raises(ValidationFailed, match="cancelled"):
            c.run_service.resume(run_id)
        with pytest.raises(NotFound):
            c.run_service.cancel(__import__("uuid").uuid4())
    finally:
        release.set()
        c.close()


def test_cancel_a_run_waiting_for_approval(tmp_path: Path) -> None:
    c = fake_container(tmp_path / "home")
    try:
        run_id = c.run_service.start(require_approval=True)
        c.run_service.wait(run_id, timeout=30)
        assert c.run_service.cancel(run_id).was_awaiting_approval
        c.run_service.wait(run_id, timeout=30)
        run = c.query_service.get_run(run_id)
        assert run.status is RunStatus.FAILED and not run.awaiting_approval
    finally:
        c.close()
