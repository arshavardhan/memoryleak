from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

import observability
from memory import DefaultMemoryService, FakeEmbeddingProvider, InMemoryMemoryRepository, make_memory_service
from ml_testing import in_agent, traced_run
from shared.models import EventType, Scope
from shared.settings import Settings

S = Scope(project_id="demo", user_id="baseline")


def test_activity_rows_link_to_run_and_event(service: DefaultMemoryService, engine: Any) -> None:
    with traced_run() as run:
        saved = in_agent("research", lambda: {"v": service.save_fact(S, "k:1", "Alpha 1")})["v"]
        in_agent("analysis", lambda: {"r": service.search(S, "Alpha", limit=3)})
        save_event = run.events(EventType.MEMORY_SAVE)[0]
        search_event = run.events(EventType.MEMORY_SEARCH)[0]
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT activity_type, run_id, event_id, agent_name, query, fact_version_ids, ranking "
                "FROM memory_activities ORDER BY created_at"
            )
        ).all()
    assert [r.activity_type for r in rows] == ["save", "search"]
    save_row, search_row = rows
    assert (save_row.run_id, save_row.event_id, save_row.agent_name) == (
        str(run.run_id),
        str(save_event.event_id),
        "research",
    )
    assert (search_row.run_id, search_row.event_id, search_row.agent_name, search_row.query) == (
        str(run.run_id),
        str(search_event.event_id),
        "analysis",
        "Alpha",
    )
    assert json.loads(search_row.fact_version_ids) == [str(saved.version_id)]
    ranking = json.loads(search_row.ranking)
    assert ranking[0]["fact_key"] == "k:1" and ranking[0]["keyword_rank"] == 1


def test_untraced_activity_has_no_invented_links(service: DefaultMemoryService, engine: Any) -> None:
    service.save_fact(S, "k:1", "Alpha 1")
    with engine.connect() as c:
        row = c.execute(text("SELECT run_id, event_id, agent_name FROM memory_activities")).one()
    assert tuple(row) == (None, None, None)


def test_in_memory_backend_is_flagged_as_fallback() -> None:
    svc = DefaultMemoryService(InMemoryMemoryRepository(), FakeEmbeddingProvider(), observability.InMemoryRecorder())
    assert svc.is_fallback is True


def test_factory_selects_backend(engine: Any) -> None:
    rec = observability.InMemoryRecorder()
    in_mem = make_memory_service(Settings(MEMORY_BACKEND="in_memory", EMBEDDING_DIMENSIONS=16), engine, rec)
    durable = make_memory_service(Settings(MEMORY_BACKEND="sqlite", EMBEDDING_DIMENSIONS=16), engine, rec)
    assert in_mem.is_fallback is True
    assert durable.is_fallback is False
