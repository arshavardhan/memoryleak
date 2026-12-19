"""Memory ledger (ADR 0006): list a scope's facts and a run's memory activity, on both backends."""

from __future__ import annotations

import pytest

from memory import DefaultMemoryService, MemoryValidationError
from ml_testing import in_agent, traced_run
from shared.models import Scope

S = Scope(project_id="demo", user_id="baseline")
OTHER = Scope(project_id="demo", user_id="sandbox-x")


def test_list_facts_newest_first_with_version_counts(any_service: DefaultMemoryService) -> None:
    any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    any_service.save_fact(S, "scooter:zippa-city:range_km", "Zippa City range_km: 70")
    any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 120")
    any_service.save_fact(OTHER, "scooter:volta-x1:range_km", "Volta X1 range_km: 40")
    facts = any_service.list_facts(S)
    assert [(f.fact.fact_key, f.versions, f.fact.content) for f in facts] == [
        ("scooter:volta-x1:range_km", 2, "Volta X1 range_km: 120"),
        ("scooter:zippa-city:range_km", 1, "Zippa City range_km: 70"),
    ]
    assert all(f.fact.is_active for f in facts)
    assert [f.fact.fact_key for f in any_service.list_facts(S, "ZIPPA")] == ["scooter:zippa-city:range_km"]
    assert len(any_service.list_facts(S, limit=1)) == 1
    with pytest.raises(MemoryValidationError):
        any_service.list_facts(S, limit=0)


def test_run_activity_lists_saves_and_searches(any_service: DefaultMemoryService) -> None:
    with traced_run() as run:
        in_agent("research", lambda: {"v": any_service.save_fact(S, "scooter:a:range_km", "A range_km: 1")})
        in_agent("analysis", lambda: {"r": any_service.search(S, "range", limit=3)})
        run_id = run.run_id
    rows = any_service.run_activity(run_id)
    assert [(a.activity_type, a.agent_name) for a in rows] == [("save", "research"), ("search", "analysis")]
    assert rows[1].query == "range" and rows[1].fact_version_ids
