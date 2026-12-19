from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from api import create_app
from app_core import VERSION, Container
from ml_testing import POISON
from shared.errors import Unauthorized

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-token-0123456789abcdefghijklmnopqrstuv"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container, token=TOKEN), base_url=BASE) as c:
        yield c


def start(client: TestClient, container: Container, faults: list[dict[str, Any]] | None = None) -> str:
    r = client.post("/api/runs", json={"faults": faults or []}, headers=AUTH)
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    container.run_service.wait(UUID(run_id), 30)
    return str(run_id)


def assert_error(r: Any, status: int, code: str) -> None:
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == {"error"} and body["error"]["code"] == code and body["error"]["message"]


# ------------------------------------------------------------------ security


def test_health_needs_no_token_and_reports_state(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() | {"database": "x"} == {
        "status": "ok",
        "database": "x",
        "memory_backend": "sqlite",
        "memory_fallback": False,
        "llm_configured": False,
        "version": VERSION,
    }
    assert (
        r.headers["x-content-type-options"] == "nosniff"
        and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    )


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}])
def test_missing_or_wrong_token_is_401(client: TestClient, headers: dict[str, str]) -> None:
    assert_error(client.get("/api/runs", headers=headers), 401, "unauthorized")


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.nip.io", "0.0.0.0:8000", "[::1]:8000"])
def test_wrong_host_is_400(client: TestClient, host: str) -> None:
    assert_error(client.get("/api/health", headers={"Host": host}), 400, "bad_host")


def test_localhost_host_is_allowed(client: TestClient) -> None:
    assert client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200


def test_cors_allows_only_dashboard_origin(client: TestClient) -> None:
    pre = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"}
    ok = client.options("/api/runs", headers={"Origin": BASE, **pre})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == BASE
    bad = client.options("/api/runs", headers={"Origin": "https://evil.example", **pre})
    assert "access-control-allow-origin" not in bad.headers
    plain = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in plain.headers


def test_body_size_limit(client: TestClient) -> None:
    assert_error(client.post("/api/runs", content=b"x" * 70_000, headers=AUTH), 413, "payload_too_large")


def test_create_app_requires_a_token(container: Container) -> None:
    with pytest.raises(Unauthorized):
        create_app(container)


# -------------------------------------------------------------------- routes


def test_every_route(client: TestClient, container: Container) -> None:
    run_id = start(client, container, [POISON])
    healthy = start(client, container)

    runs = client.get("/api/runs?limit=10", headers=AUTH).json()
    assert [r["run_id"] for r in runs] == [healthy, run_id]
    assert set(runs[0]) == {
        "run_id",
        "project_id",
        "task",
        "status",
        "is_sandbox",
        "faults",
        "started_at",
        "ended_at",
        "duration_ms",
        "total_tokens",
        "estimated_cost_usd",
        "root_cause_event_id",
        "event_count",
        "require_approval",
        "awaiting_approval",
        "cancel_requested",
        "fault_labels",
        "root_cause_confidence",
        "root_cause_title",
        "affected_steps",
    }
    detail = client.get(f"/api/runs/{run_id}", headers=AUTH).json()
    assert detail["status"] == "failed" and detail["root_cause"]["confidence"] == "confirmed"
    assert detail["root_cause_event_id"] == detail["root_cause"]["root_cause_event_id"]

    events = client.get(f"/api/runs/{run_id}/events", headers=AUTH).json()
    assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
    tail = client.get(f"/api/runs/{run_id}/events?after_sequence=40", headers=AUTH).json()
    assert tail == events[40:]

    graph = client.get(f"/api/runs/{run_id}/graph", headers=AUTH).json()
    assert any(n["is_root_cause"] for n in graph["nodes"]) and graph["edges"]
    replay = client.get(f"/api/runs/{run_id}/replay", headers=AUTH).json()
    assert replay["mode"] == "recorded" and len(replay["steps"]) == len(events)
    analytics = client.get(f"/api/runs/{run_id}/analytics", headers=AUTH).json()
    assert analytics["input_tokens"] == 840 and analytics["estimated_cost_usd"] is None
    score = client.get(f"/api/runs/{run_id}/score", headers=AUTH).json()
    assert score["fault_detected"] is True and score["root_cause_correct"] is True and score["passed"] is True
    assert_error(client.get("/api/evals/latest", headers=AUTH), 404, "not_found")
    explain = client.get(f"/api/runs/{run_id}/explain", headers=AUTH).json()
    assert explain["root_cause"] == "memory_save scooter:volta-x1:range_km v1"

    injected = client.post(f"/api/runs/{healthy}/inject-failure", json={"faults": [POISON]}, headers=AUTH)
    assert injected.status_code == 202 and injected.json()["run_id"] not in (healthy, run_id)
    container.run_service.wait(UUID(injected.json()["run_id"]), 30)

    flagged = client.post(f"/api/events/{events[1]['event_id']}/flag", json={"reason": "check"}, headers=AUTH)
    assert flagged.status_code == 200 and "manual" in flagged.json()["flags"]

    scope = {"project_id": "demo", "user_id": f"sandbox-{run_id}"}
    hits = client.post("/api/memory/search", json={"scope": scope, "query": "Volta X1 range_km"}, headers=AUTH).json()
    fact = next(h["fact"] for h in hits if h["fact"]["fact_key"] == "scooter:volta-x1:range_km")
    assert fact["content"] == "Volta X1 range_km: 40"
    history = client.get(f"/api/memory/facts/{fact['fact_id']}/history", params=scope, headers=AUTH).json()
    assert [v["version"] for v in history] == [1]


def test_error_shapes(client: TestClient) -> None:
    missing = uuid4()
    assert_error(client.get(f"/api/runs/{missing}", headers=AUTH), 404, "not_found")
    assert_error(client.get("/api/runs/not-a-uuid", headers=AUTH), 422, "validation_failed")
    assert_error(
        client.post("/api/runs", json={"faults": [{"kind": "melt", "target_agent": "x"}]}, headers=AUTH),
        422,
        "validation_failed",
    )
    assert_error(client.post("/api/runs", json={"unexpected": 1}, headers=AUTH), 422, "validation_failed")
    assert_error(
        client.post(f"/api/runs/{missing}/inject-failure", json={"faults": [POISON]}, headers=AUTH), 404, "not_found"
    )
    assert_error(
        client.post(f"/api/runs/{missing}/inject-failure", json={"faults": []}, headers=AUTH), 422, "validation_failed"
    )
    assert_error(client.post(f"/api/events/{missing}/flag", json={"reason": "x"}, headers=AUTH), 404, "not_found")
    assert_error(
        client.post("/api/memory/search", json={"scope": {"project_id": "a b"}, "query": "x"}, headers=AUTH),
        422,
        "validation_failed",
    )
    assert_error(client.get("/api/nope", headers=AUTH), 404, "not_found")
    assert_error(client.delete("/api/runs", headers=AUTH), 405, "method_not_allowed")


def test_not_implemented_becomes_501(container: Container) -> None:
    def planned(*_: Any) -> Any:
        raise NotImplementedError("planned: what-if re-execution")

    container.query_service.get_replay = planned  # type: ignore[method-assign]
    with TestClient(create_app(container, token=TOKEN), base_url=BASE) as c:
        assert_error(c.get(f"/api/runs/{uuid4()}/replay", headers=AUTH), 501, "not_implemented")


def test_openapi_and_dashboard_fallback(client: TestClient, tmp_path: Path, container: Container) -> None:
    schema = client.get("/api/openapi.json").json()
    assert "/api/runs/{run_id}/inject-failure" in schema["paths"] and "RunSummary" in schema["components"]["schemas"]
    assert "dashboard has not been built" in client.get("/").text
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<div id=root></div>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    with TestClient(create_app(container, token=TOKEN, web_dist=dist), base_url=BASE) as c:
        assert c.get("/assets/app.js").text == "console.log(1)"
        assert c.get("/runs/123").text == "<div id=root></div>"  # client-side route
        assert c.get("/../../etc/passwd").text == "<div id=root></div>"  # never escapes dist


# ---------------------------------------------------------------- websocket


@pytest.fixture
def writer(container: Container) -> Iterator[subprocess.Popen[str]]:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(str(ROOT / p) for p in ("packages", "apps", "tests/support"))}
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "tests/api/writer_process.py"), str(container.settings.MEMORY_LEAK_HOME), "poison"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=env,
    )
    yield proc
    proc.kill()
    proc.wait(10)


def _ws(client: TestClient, run_id: str, after: int = 0) -> Any:
    return client.websocket_connect(f"ws://127.0.0.1:8000/ws/runs/{run_id}?token={TOKEN}&after_sequence={after}")


def _collect(ws: Any, stop_after_events: int | None = None) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    while True:
        m = ws.receive_json()
        messages.append(m)
        if m["type"] == "analysis_ready":
            return messages
        if stop_after_events and sum(x["type"] == "event_created" for x in messages) >= stop_after_events:
            return messages


def test_websocket_streams_a_run_written_by_another_process(client: TestClient, writer: subprocess.Popen[str]) -> None:
    assert writer.stdout is not None and writer.stdin is not None
    run_id = writer.stdout.readline().strip()
    with _ws(client, run_id) as ws:
        first = ws.receive_json()
        assert first == {"type": "run_status", "run_id": run_id, "status": "running"}
        writer.stdin.write("go\n")
        writer.stdin.flush()
        messages = _collect(ws)
    types = [m["type"] for m in messages]
    events = [m["event"] for m in messages if m["type"] == "event_created"]
    assert len(events) > 40 and [e["sequence"] for e in events] == list(range(1, len(events) + 1))
    assert events[-1]["event_type"] == "run_completed"
    final_status = types.index("run_status")
    assert types[-1] == "analysis_ready" and final_status < len(types) - 1
    assert messages[final_status]["status"] == "failed"
    assert all(t == "event_created" for t in types[: types.index("run_status")])


def test_websocket_reconnect_backfills_without_gaps(client: TestClient, writer: subprocess.Popen[str]) -> None:
    assert writer.stdout is not None and writer.stdin is not None
    run_id = writer.stdout.readline().strip()
    writer.stdin.write("go\n")
    writer.stdin.flush()
    seen: list[int] = []
    with _ws(client, run_id) as ws:
        for m in _collect(ws, stop_after_events=3):
            if m["type"] == "event_created":
                seen.append(m["event"]["sequence"])
    # client reconnects: backfill over REST, then resume the stream after the last sequence
    time.sleep(0.2)
    backfill = client.get(f"/api/runs/{run_id}/events?after_sequence={seen[-1]}", headers=AUTH).json()
    seen += [e["sequence"] for e in backfill]
    with _ws(client, run_id, after=seen[-1]) as ws:
        rest = _collect(ws)
    seen += [m["event"]["sequence"] for m in rest if m["type"] == "event_created"]
    assert len(seen) > 40 and seen == list(range(1, len(seen) + 1)) and rest[-1]["type"] == "analysis_ready"


def test_websocket_rejects_bad_token_and_unknown_run(client: TestClient) -> None:
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect) as bad_token,
        client.websocket_connect(f"ws://127.0.0.1:8000/ws/runs/{uuid4()}?token=nope"),
    ):
        pass
    assert bad_token.value.code == 4401
    with pytest.raises(WebSocketDisconnect) as unknown, _ws(client, str(uuid4())):
        pass
    assert unknown.value.code == 4404


def test_approval_routes(client: TestClient, container: Container) -> None:
    r = client.post("/api/runs", json={"require_approval": True}, headers=AUTH)
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    container.run_service.wait(UUID(run_id), 30)
    detail = client.get(f"/api/runs/{run_id}", headers=AUTH).json()
    assert detail["status"] == "running" and detail["awaiting_approval"] is True
    assert_error(client.post(f"/api/runs/{run_id}/approve", json={"decision": "maybe"}, headers=AUTH), 422,
                 "validation_failed")  # fmt: skip
    assert_error(client.post(f"/api/runs/{run_id}/resume", headers=AUTH), 422, "validation_failed")
    ok = client.post(f"/api/runs/{run_id}/approve", json={"decision": "approve", "note": "fine"}, headers=AUTH)
    assert ok.status_code == 202 and ok.json() == {"run_id": run_id, "resumed_as": "approval",
                                                   "next_steps": ["approval"]}  # fmt: skip
    container.run_service.wait(UUID(run_id), 30)
    assert client.get(f"/api/runs/{run_id}", headers=AUTH).json()["status"] == "succeeded"
    assert client.post(f"/api/runs/{run_id}/approve", json={"decision": "approve"}).status_code == 401
    assert_error(client.post(f"/api/runs/{uuid4()}/resume", headers=AUTH), 404, "not_found")


def test_memory_search_filter_threshold_and_validation(client: TestClient, container: Container) -> None:
    start(client, container)
    body = {"scope": {"project_id": "demo", "user_id": "baseline"}, "query": "Volta X1 range", "limit": 10}
    hits = client.post("/api/memory/search", json=body, headers=AUTH).json()
    assert hits and all(h["similarity"] is not None for h in hits)
    only = {**body, "filter": {"field": "fact_key", "operator": "contains", "value": "zippa"}}
    filtered = client.post("/api/memory/search", json=only, headers=AUTH).json()
    assert filtered and all("zippa" in h["fact"]["fact_key"] for h in filtered)
    strict = client.post("/api/memory/search", json={**body, "threshold": 1.0}, headers=AUTH).json()
    assert len(strict) < len(hits)
    bad = {**body, "filter": {"field": "x", "operator": "like", "value": "a"}}
    assert_error(client.post("/api/memory/search", json=bad, headers=AUTH), 422, "validation_failed")
    assert_error(client.post("/api/memory/search", json={**body, "threshold": 2}, headers=AUTH), 422,
                 "validation_failed")  # fmt: skip


def test_cancel_route(client: TestClient, container: Container) -> None:
    r = client.post("/api/runs", json={"require_approval": True}, headers=AUTH)
    run_id = r.json()["run_id"]
    container.run_service.wait(UUID(run_id), 30)
    ok = client.post(f"/api/runs/{run_id}/cancel", headers=AUTH)
    assert ok.status_code == 202 and ok.json() == {"run_id": run_id, "was_awaiting_approval": True}
    container.run_service.wait(UUID(run_id), 30)
    detail = client.get(f"/api/runs/{run_id}", headers=AUTH).json()
    assert detail["status"] == "failed" and detail["cancel_requested"] is True
    assert_error(client.post(f"/api/runs/{run_id}/cancel", headers=AUTH), 422, "validation_failed")
    assert_error(client.post(f"/api/runs/{uuid4()}/cancel", headers=AUTH), 404, "not_found")


# ----------------------------------------------------------- ADR 0006 dashboard reads


def test_overview_and_savings_from_replay(client: TestClient, container: Container) -> None:
    healthy = start(client, container)
    poisoned = start(client, container, faults=[{"kind": "memory_poison", "target_agent": "research"}])
    o = client.get("/api/overview?days=7", headers=AUTH).json()
    assert o["window_days"] == 7 and len(o["daily"]) == 7
    assert o["totals"]["total_runs"] >= 2 and o["totals"]["failed_runs"] >= 1
    assert o["totals"]["expected_tokens"] > 0 and o["totals"]["tokens_saved"] == 0
    assert o["latest_failure"]["run_id"] == poisoned
    assert o["latest_failure"]["root_cause_title"] == "Poisoned memory fact"
    assert o["latest_failure"]["affected_steps"] == 3
    assert o["totals"]["expected_cost_usd"] is None  # no pricing configured: unknown, not zero

    tokens = client.get(f"/api/runs/{healthy}", headers=AUTH).json()["total_tokens"]
    assert client.get(f"/api/runs/{healthy}/replay", headers=AUTH).status_code == 200
    assert client.get(f"/api/runs/{healthy}/replay", headers=AUTH).status_code == 200  # same window: not counted twice
    after = client.get("/api/overview?days=7", headers=AUTH).json()
    assert after["totals"]["tokens_saved"] == tokens and after["insights"]["replay_tokens_saved"] == tokens
    assert_error(client.get("/api/overview?days=14", headers=AUTH), 422, "validation_failed")


def test_runs_list_search_and_status_filter(client: TestClient, container: Container) -> None:
    ok = start(client, container)
    bad = start(client, container, faults=[{"kind": "memory_poison", "target_agent": "research"}])
    failed = client.get("/api/runs?status=failed", headers=AUTH).json()
    assert [r["run_id"] for r in failed] == [bad]
    row = failed[0]
    assert row["fault_labels"] == ["Poisoned memory fact"] and row["root_cause_confidence"] == "confirmed"
    assert row["root_cause_title"] == "Poisoned memory fact" and row["affected_steps"] == 3
    assert [r["run_id"] for r in client.get(f"/api/runs?q={ok[:8]}", headers=AUTH).json()] == [ok]
    assert len(client.get("/api/runs?q=scooter", headers=AUTH).json()) == 2
    assert client.get("/api/runs?q=no-such-task", headers=AUTH).json() == []
    assert len(client.get("/api/runs?limit=1&offset=1", headers=AUTH).json()) == 1
    assert client.get("/api/runs?status=bogus", headers=AUTH).status_code == 422


def test_run_page_reads(client: TestClient, container: Container) -> None:
    run_id = start(client, container, faults=[{"kind": "memory_poison", "target_agent": "research"}])
    explain = client.get(f"/api/runs/{run_id}/explain", headers=AUTH).json()
    assert explain["title"] == "Poisoned memory fact" and explain["affected_steps"] == 3
    assert explain["description"].startswith("An incorrect memory value was injected during Research")

    impact = client.get(f"/api/runs/{run_id}/impact", headers=AUTH).json()
    assert [s["stage"] for s in impact["stages"]] == ["root_cause", "direct_impact", "downstream_impact"]
    root_id = impact["stages"][0]["event_id"]

    detail = client.get(f"/api/events/{root_id}/detail", headers=AUTH).json()
    assert detail["is_root_cause"] and detail["memory"]["fact_key"] == "scooter:volta-x1:range_km"
    assert detail["memory"]["original_value"] == "Volta X1 range_km: 115"
    assert detail["consumed_by"] and detail["parent"]["event_type"] == "agent_started"
    fact_id = detail["memory"]["fact_id"]
    scope = detail["memory"]["scope"]
    ledger = client.get(
        f"/api/memory/facts/{fact_id}/history?project_id={scope['project_id']}&user_id={scope['user_id']}",
        headers=AUTH,
    )
    assert ledger.status_code == 200 and ledger.json()[0]["content"] == "Volta X1 range_km: 40"
    assert client.get(f"/api/events/{root_id}", headers=AUTH).json()["event_id"] == root_id

    lineage = client.get(f"/api/runs/{run_id}/lineage", headers=AUTH).json()
    poisoned = next(f for f in lineage["facts"] if f["fact_key"] == "scooter:volta-x1:range_km")
    assert poisoned["versions"][0]["injected"] and poisoned["claimed_value"] == "40"

    memory = client.get(f"/api/runs/{run_id}/memory", headers=AUTH).json()
    assert [a["activity_type"] for a in memory].count("save") == 20 and "search" in {a["activity_type"] for a in memory}

    graph = client.get(f"/api/runs/{run_id}/graph", headers=AUTH).json()
    assert "consumed memory (poisoned)" in {e.get("label") for e in graph["edges"]}

    export = client.get(f"/api/runs/{run_id}/export", headers=AUTH)
    assert export.status_code == 200 and "attachment" in export.headers["content-disposition"]
    bundle = export.json()
    assert bundle["format"] == "memoryleak.run/v1" and bundle["run"]["run_id"] == run_id
    assert len(bundle["events"]) == bundle["run"]["event_count"] and bundle["impact"]["summary"]["title"]

    for path in ("impact", "lineage", "memory", "export"):
        assert_error(client.get(f"/api/runs/{uuid4()}/{path}", headers=AUTH), 404, "not_found")
    assert_error(client.get(f"/api/events/{uuid4()}/detail", headers=AUTH), 404, "not_found")


def test_memory_ledger_and_connect(client: TestClient, container: Container) -> None:
    start(client, container)
    facts = client.get("/api/memory/facts?project_id=demo&user_id=baseline&q=volta", headers=AUTH).json()
    assert len(facts) == 5 and all("volta" in f["fact"]["fact_key"] for f in facts)
    assert facts[0]["versions"] >= 1 and facts[0]["fact"]["is_active"]
    assert client.get("/api/memory/facts?project_id=demo&limit=0", headers=AUTH).status_code == 422

    info = client.get("/api/connect", headers=AUTH).json()
    assert info["api_base_url"].endswith("/api") and info["mcp_command"][-1] == "mcp"
    assert {c["client"] for c in info["mcp_clients"]} == {"Claude Desktop", "Claude Code", "Cursor"}
    assert "get_replay" in info["mcp_tools"]
    token = AUTH["Authorization"].split()[-1]
    assert token not in client.get("/api/connect", headers=AUTH).text  # the token itself is never served
    assert client.get("/api/connect").status_code == 401
