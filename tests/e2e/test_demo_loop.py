"""Step 9: the full loop on a real container (fake LLM): start → root cause → replay, and REST,
MCP (over real stdio, as Claude Code would run it) and the CLI all report the same root cause."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api import create_app
from app_core import create_token
from cli import main as cli_main
from ml_testing import POISON, fake_container

BASE = "http://127.0.0.1:8000"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


def _mcp_explain(home: Path, run_id: str) -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    exe = shutil.which("memoryleak")
    command, args = (exe, ["mcp"]) if exe else (sys.executable, ["-m", "cli.main", "mcp"])
    params = StdioServerParameters(
        command=command,
        args=args,
        env={**os.environ, "MEMORY_LEAK_HOME": str(home), "EMBEDDING_DIMENSIONS": "16"},
    )

    async def go() -> dict[str, Any]:
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("explain_failure", {"run_id": run_id})
            assert not result.is_error
            data: dict[str, Any] = result.structured_content or {}
            return data

    return asyncio.run(go())


def test_demo_loop_same_root_cause_everywhere(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    container = fake_container(home)
    token, _ = create_token(container.settings)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        with TestClient(create_app(container, token=token), base_url=BASE) as client:
            # 1. healthy run, then a poisoned sandbox run, both through REST
            healthy = client.post("/api/runs", json={}, headers=auth).json()["run_id"]
            container.run_service.wait(UUID(healthy), 30)
            poisoned = client.post(
                f"/api/runs/{healthy}/inject-failure", json={"faults": [POISON]}, headers=auth
            ).json()["run_id"]
            container.run_service.wait(UUID(poisoned), 30)

            ok = client.get(f"/api/runs/{healthy}", headers=auth).json()
            bad = client.get(f"/api/runs/{poisoned}", headers=auth).json()
            assert ok["status"] == "succeeded" and ok["root_cause"]["confidence"] == "none"
            assert bad["status"] == "failed" and bad["is_sandbox"] and bad["root_cause"]["confidence"] == "confirmed"
            rest_root = bad["root_cause"]["root_cause_event_id"]

            # 2. the root cause is the poisoned memory_save, and the graph agrees
            event = next(
                e for e in client.get(f"/api/runs/{poisoned}/events", headers=auth).json() if e["event_id"] == rest_root
            )
            assert event["event_type"] == "memory_save" and event["is_injected"]
            graph = client.get(f"/api/runs/{poisoned}/graph", headers=auth).json()
            assert [n["event_id"] for n in graph["nodes"] if n["is_root_cause"]] == [rest_root]

            # 3. replay steps through the poison with recorded data only
            replay = client.get(f"/api/runs/{poisoned}/replay", headers=auth).json()
            final = replay["steps"][-1]["state_snapshot"]
            assert replay["mode"] == "recorded"
            assert {"fact_key": "scooter:volta-x1:range_km", "value": "40"} in final["report"]["claims"]
    finally:
        container.close()

    # 4. MCP over stdio (separate process, real `memoryleak mcp`) gives the same answer
    mcp_data = _mcp_explain(home, poisoned)
    assert mcp_data["explanation"]["root_cause_event_id"] == rest_root

    # 5. the CLI gives the same answer
    monkeypatch.setenv("MEMORY_LEAK_HOME", str(home))
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "16")
    out = CliRunner().invoke(cli_main.app, ["explain", poisoned])
    assert out.exit_code == 0, out.output
    assert "Root cause (confirmed): memory_save scooter:volta-x1:range_km v1" in out.output
    assert "expected 115, got 40" in out.output
