from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text

import observability
from memory import DefaultMemoryService, EmbeddingError, FakeEmbeddingProvider, MemoryValidationError
from memory.storage import SqliteMemoryRepository
from ml_testing import in_agent, traced_run
from shared.models import EventType, Scope

S = Scope(project_id="demo", user_id="baseline")


def _count(engine: Any, table: str) -> int:
    with engine.connect() as c:
        return int(c.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


def test_save_creates_active_version_one(any_service: DefaultMemoryService) -> None:
    v = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115", {"source": "dataset"})
    assert (v.version, v.is_active, v.metadata) == (1, True, {"source": "dataset"})
    assert v.embedding_model == "fake-embedding"
    assert v.source_event_id is None  # no trace context, nothing invented


def test_save_writes_every_table_once(service: DefaultMemoryService, engine: Any) -> None:
    service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    for table in ("memory_facts", "memory_fact_versions", "memory_vectors", "memory_fts", "memory_activities"):
        assert _count(engine, table) == 1, table


def test_embedding_failure_stores_nothing(engine: Any) -> None:
    svc = DefaultMemoryService(
        SqliteMemoryRepository(engine, 16), FakeEmbeddingProvider(16, fail=True), observability.InMemoryRecorder()
    )
    with traced_run() as run:
        with pytest.raises(EmbeddingError):
            in_agent("research", lambda: {"f": svc.save_fact(S, "k:1", "Alpha 1")})
        (save,) = run.events(EventType.MEMORY_SAVE)
        assert save.status.value == "failed" and save.error_type == "EmbeddingError"
    for table in ("memory_facts", "memory_fact_versions", "memory_vectors", "memory_fts", "memory_activities"):
        assert _count(engine, table) == 0, table


def test_wrong_dimension_embedding_is_an_error(engine: Any) -> None:
    class Short(FakeEmbeddingProvider):
        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[0.1] * 3 for _ in texts]

    svc = DefaultMemoryService(SqliteMemoryRepository(engine, 16), Short(16), observability.InMemoryRecorder())
    with pytest.raises(EmbeddingError):
        svc.save_fact(S, "k:1", "Alpha")
    assert _count(engine, "memory_facts") == 0


def test_adapter_crash_becomes_embedding_error(engine: Any) -> None:
    class Boom(FakeEmbeddingProvider):
        def embed(self, texts: list[str]) -> list[list[float]]:
            raise TimeoutError("provider timed out")

    svc = DefaultMemoryService(SqliteMemoryRepository(engine, 16), Boom(16), observability.InMemoryRecorder())
    with pytest.raises(EmbeddingError, match="TimeoutError"):
        svc.save_fact(S, "k:1", "Alpha")


def test_identical_content_creates_no_version(any_service: DefaultMemoryService) -> None:
    with traced_run() as run:
        first = in_agent("research", lambda: {"v": any_service.save_fact(S, "k:1", "Alpha 1")})["v"]
        again = in_agent("research", lambda: {"v": any_service.save_fact(S, "k:1", "Alpha 1")})["v"]
        assert again.version_id == first.version_id
        assert len(any_service.get_history(S, first.fact_id)) == 1
        saves = run.events(EventType.MEMORY_SAVE)
        assert [s.metadata.get("unchanged") for s in saves] == [None, True]


def test_traced_save_links_version_to_span(any_service: DefaultMemoryService) -> None:
    with traced_run() as run:
        v = in_agent("research", lambda: {"v": any_service.save_fact(S, "k:1", "Alpha 1")})["v"]
        (save,) = run.events(EventType.MEMORY_SAVE)
        assert v.source_event_id == save.event_id
        assert v.source_run_id == run.run_id and v.created_by_agent == "research"
        assert save.output_payload == {
            "fact_id": str(v.fact_id),
            "version_id": str(v.version_id),
            "fact_key": "k:1",
            "version": 1,
            "content": "Alpha 1",
        }


@pytest.mark.parametrize(
    ("key", "content"),
    [("", "x"), ("Has Space", "x"), ("k:1", "   "), ("k:1", "x" * 4001)],
)
def test_invalid_facts_rejected(any_service: DefaultMemoryService, key: str, content: str) -> None:
    with pytest.raises(MemoryValidationError):
        any_service.save_fact(S, key, content)
