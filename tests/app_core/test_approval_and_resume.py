"""Human approval and crash resume through the real container: SQLite event store + SQLite
checkpointer, across separate container instances (as separate CLI processes would be)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from agent_runtime.fakes import DEMO_USAGE, PLAN, faithful_analysis
from agent_runtime.llm import FakeChatModel
from app_core import build_container
from memory import FakeEmbeddingProvider
from ml_testing import fake_container
from shared.errors import NotFound, ProviderError, ValidationFailed
from shared.models import EventType, RunStatus
from shared.settings import Settings


def test_approve_from_a_second_process(tmp_path: Path) -> None:
    home = tmp_path / "home"
    first = fake_container(home)
    try:
        run_id = first.run_service.start(require_approval=True)
        first.run_service.wait(run_id, timeout=30)
        run = first.query_service.get_run(run_id)
        assert run.status is RunStatus.RUNNING and run.awaiting_approval and run.require_approval
        assert first.runs.get(run_id).root_cause is None  # type: ignore[union-attr]  # no outcome yet
        assert "waiting for a person" in first.query_service.explain_failure(run_id).text
        if os.name != "nt":  # Windows has no Unix permission bits
            assert (home / "checkpoints.db").stat().st_mode & 0o777 == 0o600
    finally:
        first.close()

    second = fake_container(home)  # a new process: the pause survives in checkpoints.db
    try:
        resumed = second.run_service.approve(run_id, "approve", "ok")
        assert resumed.resumed_as == "approval" and resumed.next_steps == ["approval"]
        second.run_service.wait(run_id, timeout=30)
        run = second.query_service.get_run(run_id)
        assert run.status is RunStatus.SUCCEEDED and not run.awaiting_approval
        events = second.query_service.list_events(run_id)
        assert [e.sequence for e in events] == list(range(1, len(events) + 1))
        assert len([e for e in events if e.event_type is EventType.RUN_STARTED]) == 1
        assert run.root_cause is not None and run.root_cause.confidence == "none"
    finally:
        second.close()


def test_reject_fails_the_run_and_is_the_root_cause(tmp_path: Path) -> None:
    c = fake_container(tmp_path / "home")
    try:
        run_id = c.run_service.start(require_approval=True)
        c.run_service.wait(run_id, timeout=30)
        c.run_service.approve(run_id, "Reject", "range claim looks off")
        c.run_service.wait(run_id, timeout=30)
        run = c.query_service.get_run(run_id)
        assert run.status is RunStatus.FAILED
        assert run.root_cause is not None
        root = c.query_service.get_event(run.root_cause.root_cause_event_id)  # type: ignore[arg-type]
        assert "rejected_by_reviewer" in root.flags and root.error_message == "range claim looks off"
    finally:
        c.close()


def test_approve_and_resume_refuse_what_they_cannot_do(tmp_path: Path) -> None:
    c = fake_container(tmp_path / "home")
    try:
        normal = c.run_service.start()
        c.run_service.wait(normal, timeout=30)
        with pytest.raises(ValidationFailed, match="already succeeded"):
            c.run_service.approve(normal, "approve")
        with pytest.raises(ValidationFailed, match="already succeeded"):
            c.run_service.resume(normal)
        with pytest.raises(ValidationFailed, match="approve' or 'reject"):
            c.run_service.approve(normal, "maybe")
        with pytest.raises(NotFound):
            c.run_service.resume(__import__("uuid").uuid4())
        paused = c.run_service.start(require_approval=True)
        c.run_service.wait(paused, timeout=30)
        with pytest.raises(ValidationFailed, match="approve or reject it instead"):
            c.run_service.resume(paused)
    finally:
        c.close()


def test_a_crashed_run_resumes_in_a_new_process(tmp_path: Path) -> None:
    home = tmp_path / "home"
    calls = {"n": 0}

    def flaky(messages: list[dict[str, Any]]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProviderError("connection refused: is `ollama serve` running?")
        return faithful_analysis(messages)

    def container() -> Any:
        cfg = Settings(MEMORY_LEAK_HOME=home, EMBEDDING_DIMENSIONS=16, _env_file=None)  # type: ignore[call-arg]
        chat = FakeChatModel({"Plan": PLAN, "Recommendation": flaky}, usage=DEMO_USAGE)
        return build_container(cfg, chat=chat, embedder=FakeEmbeddingProvider(16))

    first = container()
    try:
        run_id = first.run_service.start()
        first.run_service.wait(run_id, timeout=30)
        assert first.query_service.get_run(run_id).status is RunStatus.FAILED
    finally:
        first.close()

    second = container()
    try:
        resumed = second.run_service.resume(run_id)
        assert resumed.resumed_as == "crash" and resumed.next_steps == ["analysis"]
        second.run_service.wait(run_id, timeout=30)
        run = second.query_service.get_run(run_id)
        assert run.status is RunStatus.SUCCEEDED and run.ended_at is not None
        assert run.root_cause is not None and run.root_cause.confidence == "none"
        events = second.query_service.list_events(run_id)
        saves = [e for e in events if e.event_type is EventType.MEMORY_SAVE]
        assert len(saves) == 20  # research was not repeated
        insights = second.query_service.overview(7).insights
        assert insights.resume_tokens_saved == 500  # the planner call that the resume did not repeat
    finally:
        second.close()


def test_reset_demo_drops_checkpoints(tmp_path: Path) -> None:
    from app_core import reset_demo

    c = fake_container(tmp_path / "home")
    try:
        run_id = c.run_service.start(require_approval=True)
        c.run_service.wait(run_id, timeout=30)
        settings = c.settings
    finally:
        c.close()
    counts = reset_demo(settings)
    assert counts["runs"] == 1 and counts["checkpoints"] == 1
