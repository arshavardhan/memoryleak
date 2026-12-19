from __future__ import annotations

from typing import Any

from sqlalchemy import text

from memory import DefaultMemoryService
from shared.models import Scope

S = Scope(project_id="demo", user_id="baseline")


def test_update_keeps_history_newest_first(any_service: DefaultMemoryService) -> None:
    v1 = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    v2 = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 120")
    v3 = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 125")
    assert v1.fact_id == v2.fact_id == v3.fact_id
    history = any_service.get_history(S, v1.fact_id)
    assert [(h.version, h.is_active) for h in history] == [(3, True), (2, False), (1, False)]
    assert [h.content for h in history][-1] == "Volta X1 range_km: 115"


def test_update_deactivates_old_vector(service: DefaultMemoryService, engine: Any) -> None:
    service.save_fact(S, "k:1", "Alpha 1")
    service.save_fact(S, "k:1", "Alpha 2")
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT v.version, mv.is_active FROM memory_vectors mv "
                "JOIN memory_fact_versions v ON v.rowid = mv.version_rowid ORDER BY v.version"
            )
        ).all()
        active = c.execute(text("SELECT count(*) FROM memory_facts WHERE active_version_id IS NOT NULL")).scalar_one()
    assert [tuple(r) for r in rows] == [(1, 0), (2, 1)]
    assert active == 1


def test_similar_embeddings_never_merge_facts(any_service: DefaultMemoryService) -> None:
    a = any_service.save_fact(S, "scooter:volta-x1:range_km", "Volta X1 range_km: 115")
    b = any_service.save_fact(S, "scooter:volta-x2:range_km", "Volta X1 range_km: 115")  # identical text, other key
    assert a.fact_id != b.fact_id
    assert b.version == 1
