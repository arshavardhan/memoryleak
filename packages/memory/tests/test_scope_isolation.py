from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text

from memory import DefaultMemoryService, MemoryValidationError, scope_key
from shared.models import Scope

A = Scope(project_id="demo", user_id="baseline")
B = Scope(project_id="demo", user_id=f"sandbox-{uuid4()}")
OTHER_PROJECT = Scope(project_id="other", user_id="baseline")
NO_USER = Scope(project_id="demo")


def test_scope_key_format() -> None:
    assert scope_key(A) == "demo:baseline"
    assert scope_key(NO_USER) == "demo:"


@pytest.mark.parametrize("bad", [Scope(project_id=""), Scope(project_id="a:b"), Scope(project_id="x", user_id="a b")])
def test_invalid_scopes_rejected(any_service: DefaultMemoryService, bad: Scope) -> None:
    with pytest.raises(MemoryValidationError):
        any_service.save_fact(bad, "k", "c")


def test_search_never_crosses_scopes(any_service: DefaultMemoryService) -> None:
    any_service.save_fact(A, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    any_service.save_fact(B, "scooter:volta-x1:range_km", "Volta X1 range_km: 40")
    any_service.save_fact(OTHER_PROJECT, "scooter:volta-x1:range_km", "Volta X1 range_km: 999")
    any_service.save_fact(NO_USER, "scooter:volta-x1:range_km", "Volta X1 range_km: 1")

    for scope, expected in [(A, "115"), (B, "40"), (OTHER_PROJECT, "999"), (NO_USER, "1")]:
        results = any_service.search(scope, "Volta X1 range", limit=10)
        assert [r.fact.content.rsplit(": ", 1)[1] for r in results] == [expected]


def test_baseline_unaffected_by_sandbox_updates(any_service: DefaultMemoryService) -> None:
    base = any_service.save_fact(A, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    any_service.save_fact(B, "scooter:volta-x1:range_km", "Volta X1 range_km: 40")
    any_service.save_fact(B, "scooter:volta-x1:range_km", "Volta X1 range_km: 41")
    assert any_service.get_history(A, base.fact_id) == [base]
    (hit,) = any_service.search(A, "Volta X1 range", limit=5)
    assert hit.fact.version_id == base.version_id and hit.fact.version == 1


def test_history_not_readable_from_another_scope(any_service: DefaultMemoryService) -> None:
    v = any_service.save_fact(B, "scooter:volta-x1:range_km", "Volta X1 range_km: 40")
    assert any_service.get_history(A, v.fact_id) == []
    assert any_service.get_history(OTHER_PROJECT, v.fact_id) == []
    assert any_service.get_history(B, v.fact_id)[0].version_id == v.version_id


def test_same_key_in_two_scopes_is_two_facts(service: DefaultMemoryService, engine: Any) -> None:
    a = service.save_fact(A, "k:1", "Alpha 1")
    b = service.save_fact(B, "k:1", "Alpha 1")
    assert a.fact_id != b.fact_id
    with engine.connect() as c:
        partitions = {r[0] for r in c.execute(text("SELECT scope_key FROM memory_vectors"))}
    assert partitions == {scope_key(A), scope_key(B)}
