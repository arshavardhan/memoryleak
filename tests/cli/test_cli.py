from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from cli import main
from ml_testing import fake_container

runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    h = tmp_path / "home"
    monkeypatch.setenv("MEMORY_LEAK_HOME", str(h))
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "16")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    # the CLI builds the real container; swap in the fake model/embedder for tests
    monkeypatch.setattr(main, "_container", lambda: fake_container(h))
    yield h


def test_init_creates_home_token_and_database(home: Path) -> None:
    r = runner.invoke(main.app, ["init"])
    assert r.exit_code == 0, r.output
    assert "token     created" in r.output and "schema 0003" in r.output
    if os.name != "nt":  # Windows has no Unix permission bits
        assert (home / "token").stat().st_mode & 0o777 == 0o600 and (home.stat().st_mode & 0o777) == 0o700
    again = runner.invoke(main.app, ["init"])
    assert "token     kept" in again.output


def test_run_demo_with_fault_and_explain(home: Path) -> None:
    runner.invoke(main.app, ["init"])
    r = runner.invoke(main.app, ["run-demo", "--fault", "memory_poison:research"])
    assert r.exit_code == 0, r.output
    assert "(sandbox)" in r.output and "Root cause (confirmed): memory_save scooter:volta-x1:range_km v1" in r.output
    e = runner.invoke(main.app, ["explain", "latest"])
    assert e.exit_code == 0 and "expected 115, got 40" in e.output
    assert runner.invoke(main.app, ["explain", "nope"]).exit_code == 1


def test_bad_fault_is_a_usage_error(home: Path) -> None:
    r = runner.invoke(main.app, ["run-demo", "--fault", "melt"])
    assert r.exit_code == 2 and "kind:agent" in r.output


def test_doctor_reports_fixes(home: Path) -> None:
    before = runner.invoke(main.app, ["doctor"])
    assert before.exit_code == 1 and "memoryleak init" in before.output
    runner.invoke(main.app, ["init"])
    after = runner.invoke(main.app, ["doctor"])
    lines = {line.split()[1]: line.split()[0] for line in after.output.splitlines() if line[:3] in ("ok ", "FIX")}
    assert lines["database"] == "ok" and lines["token"] == "ok" and lines["sqlite-vec"] == "ok"
    assert lines["llm"] == "FIX" and "LLM_API_KEY" in after.output


def test_serve_refuses_without_token(home: Path) -> None:
    r = runner.invoke(main.app, ["serve"])
    assert r.exit_code == 1 and "memoryleak init" in r.output


def test_settings_errors_are_reported(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    monkeypatch.setenv("API_HOST", "0.0.0.0")
    r = runner.invoke(main.app, ["init"])
    assert r.exit_code == 2 and "127.0.0.1" in r.output


def test_parse_fault() -> None:
    spec: Any = main.parse_fault("tool_error:research")
    assert (spec.kind.value, spec.target_agent) == ("tool_error", "research")


def test_score_and_eval_commands(home: Path) -> None:
    runner.invoke(main.app, ["init"])
    runner.invoke(main.app, ["run-demo"])
    s = runner.invoke(main.app, ["score", "latest"])
    assert s.exit_code == 0 and s.output.startswith("PASS  100.0  healthy")
    out = home / "report.json"
    e = runner.invoke(main.app, ["eval", "--healthy", "2", "--fault-repeats", "1", "--json", str(out)])
    assert e.exit_code == 0, e.output
    assert "EVAL PASSED" in e.output and "fault detection     100%" in e.output and out.exists()
    strict = runner.invoke(main.app, ["eval", "--healthy", "1", "--fault-repeats", "0", "--min-quality", "101"])
    assert strict.exit_code == 2  # threshold must be 0-100 (validation)


def test_approval_flow_across_commands(home: Path) -> None:
    runner.invoke(main.app, ["init"])
    r = runner.invoke(main.app, ["run-demo", "--require-approval"])
    assert r.exit_code == 0, r.output
    assert "is waiting for approval" in r.output and "memoryleak approve" in r.output
    run_id = r.output.split()[1]
    a = runner.invoke(main.app, ["approve", run_id, "--note", "checked"])
    assert a.exit_code == 0, a.output
    assert "approved; continuing: approval" in a.output and "succeeded" in a.output
    again = runner.invoke(main.app, ["approve", run_id])
    assert again.exit_code == 1 and "already succeeded" in again.output
    assert runner.invoke(main.app, ["resume", run_id]).exit_code == 1


def test_cancel_command(home: Path) -> None:
    runner.invoke(main.app, ["init"])
    r = runner.invoke(main.app, ["run-demo", "--require-approval"])
    run_id = r.output.split()[1]
    c = runner.invoke(main.app, ["cancel", run_id])
    assert c.exit_code == 0, c.output
    assert "cancel requested (it was waiting for approval)" in c.output
    assert "already failed" in runner.invoke(main.app, ["cancel", run_id]).output
