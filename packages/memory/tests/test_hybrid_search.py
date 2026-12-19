from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from memory import DefaultMemoryService, MemoryValidationError, reciprocal_rank_fusion
from memory.storage.sqlite_repository import fts_query
from ml_testing import in_agent, traced_run
from shared.models import EventType, FactVersion, Scope

S = Scope(project_id="demo", user_id="baseline")


def fv(key: str) -> FactVersion:
    return FactVersion(
        fact_id=uuid4(),
        version_id=uuid4(),
        fact_key=key,
        version=1,
        content=key,
        metadata={},
        is_active=True,
        created_by_agent=None,
        source_run_id=None,
        source_event_id=None,
        embedding_model=None,
        created_at=datetime.now(UTC),
    )


def test_rrf_scores_and_order() -> None:
    a, b, c, d = fv("a"), fv("b"), fv("c"), fv("d")
    vector = [(a, 1), (b, 2), (c, 3)]
    keyword = [(c, 1), (a, 2), (d, 3)]
    results = reciprocal_rank_fusion(vector, keyword, limit=10)
    assert [r.fact.fact_key for r in results] == ["a", "c", "b", "d"]
    assert results[0].score == pytest.approx(1 / 61 + 1 / 62)
    assert results[1].score == pytest.approx(1 / 63 + 1 / 61)
    assert (results[2].vector_rank, results[2].keyword_rank) == (2, None)
    assert (results[3].vector_rank, results[3].keyword_rank) == (None, 3)


def test_rrf_limit() -> None:
    assert len(reciprocal_rank_fusion([(fv(str(i)), i) for i in range(1, 9)], [], limit=3)) == 3


def test_fts_query_is_quoted() -> None:
    assert fts_query('Volta "X1" OR NEAR(') == '"volta" OR "x1" OR "or" OR "near"'
    assert fts_query("  ;; ") == ""


def _seed(service: DefaultMemoryService) -> None:
    for name, rng, price in [("Volta X1", 115, 129999), ("Zippa City", 70, 99000), ("Kaveri E2", 140, 164999)]:
        slug = name.lower().replace(" ", "-")
        service.save_fact(S, f"scooter:{slug}:range_km", f"{name} range_km: {rng}")
        service.save_fact(S, f"scooter:{slug}:price_inr", f"{name} price_inr: {price}")


def test_hybrid_search_puts_keyword_and_vector_hits_first(any_service: DefaultMemoryService) -> None:
    _seed(any_service)
    results = any_service.search(S, "Volta X1", limit=3)
    top_two = {r.fact.fact_key for r in results[:2]}
    assert top_two == {"scooter:volta-x1:range_km", "scooter:volta-x1:price_inr"}
    assert all(r.keyword_rank is not None and r.vector_rank is not None for r in results[:2])
    assert results == sorted(results, key=lambda r: -r.score)


def test_search_returns_only_active_versions(any_service: DefaultMemoryService) -> None:
    any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 120")
    results = any_service.search(S, "Volta X1 range_km 115", limit=10)
    assert [(r.fact.version, r.fact.content) for r in results] == [(2, "Volta X1 range_km: 120")]


def test_traced_search_records_span_with_caused_by(any_service: DefaultMemoryService) -> None:
    with traced_run() as run:
        in_agent("research", lambda: (_seed(any_service), {})[1])
        results = in_agent("analysis", lambda: {"r": any_service.search(S, "Volta X1", limit=2)})["r"]
        (search,) = run.events(EventType.MEMORY_SEARCH)
        saves = {e.event_id for e in run.events(EventType.MEMORY_SAVE)}
        assert search.caused_by_event_ids == [r.fact.source_event_id for r in results]
        assert set(search.caused_by_event_ids) <= saves
        assert search.output_payload is not None and len(search.output_payload["results"]) == 2


@pytest.mark.parametrize(("query", "limit"), [("", 5), ("x", 0), ("x", 51), ("q" * 1001, 5)])
def test_invalid_queries_rejected(any_service: DefaultMemoryService, query: str, limit: int) -> None:
    with pytest.raises(MemoryValidationError):
        any_service.search(S, query, limit=limit)
