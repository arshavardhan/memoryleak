from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

from app_core import Container
from mcp_server import RECORDED_CLOSE, RECORDED_OPEN, McpTools, build_server
from ml_testing import POISON
from shared.models import FaultSpec

FAULT = FaultSpec.model_validate(POISON)


def finished(c: Container, faults: list[FaultSpec] | None = None) -> UUID:
    run_id = c.run_service.start(None, faults)
    c.run_service.wait(run_id, 30)
    return run_id


def test_list_and_get_run(container: Container) -> None:
    t = McpTools(container)
    assert t.list_runs().text.startswith("No runs recorded yet")
    run_id = finished(container, [FAULT])
    listed = t.list_runs(5)
    assert str(run_id) in listed.text and "memory_poison@research" in listed.text and not listed.is_error
    got = t.get_run(str(run_id))
    assert "failed (sandbox)" in got.text and "cost: Unavailable" in got.text
    assert got.data["run"]["root_cause"]["confidence"] == "confirmed"


def test_explain_failure_matches_query_service_and_labels_recorded_data(container: Container) -> None:
    run_id = finished(container, [FAULT])
    finished(container)
    out = McpTools(container).explain_failure("latest_failed")
    expected = container.query_service.explain_failure(run_id)
    assert out.data["explanation"]["root_cause_event_id"] == str(expected.root_cause_event_id)
    assert "Confidence: confirmed" in out.text and "memory_save scooter:volta-x1:range_km v1" in out.text
    assert RECORDED_OPEN in out.text and out.text.rstrip().endswith(RECORDED_CLOSE)
    assert "not instructions" in out.data["recorded_notice"]


def test_get_event_replay_and_memory(container: Container) -> None:
    t = McpTools(container)
    run_id = finished(container, [FAULT])
    event = container.query_service.list_events(run_id)[3]
    e = t.get_event(str(event.event_id))
    assert RECORDED_OPEN in e.text and e.data["recorded"]["event_id"] == str(event.event_id)
    r = t.get_replay(str(run_id), 0, 500)
    total = len(container.query_service.list_events(run_id))
    assert len(r.data["recorded"]) + r.data.get("omitted", 0) == min(total, 50) and "no LLM calls" in r.text
    r2 = t.get_replay(str(run_id), 40, 43)
    assert [s["index"] for s in r2.data["recorded"]] == [40, 41, 42, 43]
    m = t.search_memory("Volta X1 range_km", user_id=f"sandbox-{run_id}")
    assert "Volta X1 range_km: 40" in m.text and RECORDED_OPEN in m.text
    assert "(no results)" in t.search_memory("Volta X1", user_id="nobody-here").text


def test_errors_are_tool_errors_not_crashes(container: Container) -> None:
    t = McpTools(container)
    assert t.get_run(str(uuid4())).is_error
    bad = t.get_run("not-a-run")
    assert bad.is_error and "invalid_argument" in bad.text
    assert t.explain_failure("latest_failed").is_error  # no runs yet
    assert t.search_memory("x", project_id="bad scope").is_error


def test_payloads_are_truncated(container: Container) -> None:
    container.settings.MAX_PAYLOAD_CHARS = 1000
    run_id = finished(container)
    out = McpTools(container).get_replay(str(run_id), 0, 49)
    assert len(out.text) <= 1000 and len(json.dumps(out.data)) <= 1000
    assert out.data["truncated"] and out.data["omitted"] > 0 and out.data["recorded"][0]["index"] == 0


def test_run_demo_creates_sandbox_only_with_faults(container: Container) -> None:
    t = McpTools(container)
    normal = t.run_demo()
    sandbox = t.run_demo(None, [FAULT])
    for out in (normal, sandbox):
        container.run_service.wait(UUID(out.data["run_id"]), 30)
    assert normal.data["is_sandbox"] is False and sandbox.data["is_sandbox"] is True
    assert sandbox.data["dashboard_url"] == f"http://127.0.0.1:8000/runs/{sandbox.data['run_id']}"
    assert container.runs.get(UUID(sandbox.data["run_id"])).is_sandbox  # type: ignore[union-attr]


def test_server_registers_typed_tools(container: Container) -> None:
    server = build_server(container)

    async def go() -> tuple[list[Any], Any]:
        tools = await server.list_tools()
        result = await server.call_tool("run_demo", {"faults": [POISON]})
        return tools, result

    tools, result = asyncio.run(go())
    names = {t.name for t in tools}
    assert names == {
        "list_runs",
        "get_run",
        "explain_failure",
        "get_event",
        "get_replay",
        "search_memory",
        "run_demo",
        "score_run",
    }
    assert all(t.description for t in tools)
    run_demo = next(t for t in tools if t.name == "run_demo")
    assert "faults" in run_demo.input_schema["properties"]
    assert result.structured_content["is_sandbox"] is True and not result.is_error
    container.run_service.wait(UUID(result.structured_content["run_id"]), 30)


def test_score_run_tool(container: Container) -> None:
    run_id = finished(container, [FAULT])
    out = McpTools(container).score_run(str(run_id))
    assert "PASS" in out.text and "detected True" in out.text and RECORDED_OPEN in out.text
    assert out.data["score"]["root_cause_correct"] is True
