"""Supermemory-inspired features, local: filters, similarity threshold, forgetting, relations, drift."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from memory import DefaultMemoryService, MemoryValidationError
from memory.filters import validate_filter
from ml_testing import in_agent, traced_run
from shared.models import EventType, Scope

S = Scope(project_id="demo", user_id="baseline")
SANDBOX = Scope(project_id="demo", user_id="sandbox-1")


def seed(svc: DefaultMemoryService) -> None:
    svc.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115", {"source": "dataset", "rank": 1,
                                                                           "tags": ["ev", "commuter"]})  # fmt: skip
    svc.save_fact(S, "scooter:zippa-city:range_km", "Zippa City range_km: 70", {"source": "dataset", "rank": 3,
                                                                               "tags": ["ev"]})  # fmt: skip
    svc.save_fact(S, "scooter:kaveri-e2:range_km", "Kaveri E2 range_km: 140", {"source": "blog", "rank": 2})


def keys(results: list[Any]) -> set[str]:
    return {r.fact.fact_key for r in results}


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ({"field": "source", "operator": "eq", "value": "dataset"}, {"scooter:volta-x1:range_km",
                                                                    "scooter:zippa-city:range_km"}),
        ({"field": "source", "operator": "neq", "value": "dataset"}, {"scooter:kaveri-e2:range_km"}),
        ({"field": "rank", "operator": "lte", "value": 2}, {"scooter:volta-x1:range_km", "scooter:kaveri-e2:range_km"}),
        ({"field": "tags", "operator": "arrayContains", "value": "commuter"}, {"scooter:volta-x1:range_km"}),
        ({"field": "fact_key", "operator": "contains", "value": "ZIPPA"}, {"scooter:zippa-city:range_km"}),
        ({"operator": "and", "operands": [
            {"field": "source", "operator": "eq", "value": "dataset"},
            {"operator": "or", "operands": [{"field": "rank", "operator": "gt", "value": 2},
                                            {"field": "tags", "operator": "arrayContains", "value": "commuter"}]},
        ]}, {"scooter:volta-x1:range_km", "scooter:zippa-city:range_km"}),
        ({"field": "fact_key", "operator": "contains", "value": "ZIPPA", "caseSensitive": True}, set()),
    ],
)  # fmt: skip
def test_metadata_filters(any_service: DefaultMemoryService, expr: dict[str, Any], expected: set[str]) -> None:
    seed(any_service)
    assert keys(any_service.search(S, "range_km", limit=10, filter=expr)) == expected


@pytest.mark.parametrize(
    "bad",
    [
        {"field": "x", "operator": "like", "value": "a"},
        {"field": "bad key!", "operator": "eq", "value": "a"},
        {"field": "n", "operator": "gt", "value": "5"},
        {"operator": "and", "operands": []},
        {"operator": "and", "operands": [{"operator": "or", "operands": [{"operator": "and", "operands": [
            {"operator": "or", "operands": [{"operator": "and", "operands": [
                {"field": "a", "operator": "eq", "value": 1}]}]}]}]}]},
    ],
)  # fmt: skip
def test_invalid_filters_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(MemoryValidationError):
        validate_filter(bad)


def test_results_carry_similarity_and_threshold_cuts(any_service: DefaultMemoryService) -> None:
    seed(any_service)
    results = any_service.search(S, "Volta X1 range_km 115", limit=10)
    assert all(r.similarity is not None and -1.0 <= r.similarity <= 1.0 for r in results)
    top = max(r.similarity or 0 for r in results)
    strict = any_service.search(S, "Volta X1 range_km 115", limit=10, threshold=top)
    assert len(strict) >= 1 and all((r.similarity or 0) >= top for r in strict)
    assert len(strict) <= len(results)
    with pytest.raises(MemoryValidationError):
        any_service.search(S, "x", threshold=1.5)


def test_expired_facts_are_forgotten_but_kept_for_audit(any_service: DefaultMemoryService) -> None:
    past = datetime.now(UTC) - timedelta(minutes=1)
    gone = any_service.save_fact(S, "promo:festival-discount", "Festival discount: 5000", expires_at=past)
    any_service.save_fact(S, "promo:loyalty", "Loyalty discount: 2000",
                          expires_at=datetime.now(UTC) + timedelta(days=1))  # fmt: skip
    assert keys(any_service.search(S, "discount", limit=10)) == {"promo:loyalty"}
    with_forgotten = any_service.search(S, "discount", limit=10, include_forgotten=True)
    assert keys(with_forgotten) == {"promo:loyalty", "promo:festival-discount"}
    assert any_service.get_history(S, gone.fact_id)[0].metadata["expires_at"] == past.isoformat()
    with pytest.raises(MemoryValidationError):
        any_service.save_fact(S, "promo:x", "X: 1", expires_at=datetime.now())  # naive datetime


def test_new_value_records_an_updates_relation(any_service: DefaultMemoryService) -> None:
    v1 = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    v2 = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 120")
    assert "relation" not in v1.metadata
    assert v2.metadata["relation"] == "updates"
    assert v2.metadata["updates_version_id"] == str(v1.version_id)
    assert v2.metadata["previous_content"] == "Volta X1 range_km: 115"


def test_sandbox_value_that_differs_from_baseline_is_marked_as_drift(any_service: DefaultMemoryService) -> None:
    base = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    same = any_service.save_fact(SANDBOX, "scooter:volta-x1:price_inr", "Volta X1 price_inr: 129999")
    with traced_run() as run:
        poisoned = in_agent(
            "research",
            lambda: {"v": any_service.save_fact(SANDBOX, "scooter:volta-x1:range_km", "Volta X1 range_km: 40")},
        )["v"]
        (save,) = run.events(EventType.MEMORY_SAVE)
    drift = poisoned.metadata["diverges_from_baseline"]
    assert drift == {"scope": "baseline", "version_id": str(base.version_id), "content": "Volta X1 range_km: 115"}
    assert save.metadata["diverges_from_baseline"]["content"] == "Volta X1 range_km: 115"
    assert "diverges_from_baseline" not in same.metadata  # no baseline value to compare with
