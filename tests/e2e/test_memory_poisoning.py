"""Step 5: memory poisoning end to end, on the real SQLite memory engine."""

from __future__ import annotations

from pathlib import Path

import observability
from agent_runtime import scope_for
from memory import DefaultMemoryService, FakeEmbeddingProvider, SqliteMemoryRepository
from ml_testing import WorkflowHarness, sqlite_engine
from shared.models import EventType, FaultKind, FaultSpec, RunStatus, Scope

KEY = "scooter:volta-x1:range_km"


def test_poison_is_traced_from_save_to_analysis_and_never_leaks(tmp_path: Path) -> None:
    engine = sqlite_engine(str(tmp_path / "memoryleak.db"), 16)
    memory = DefaultMemoryService(
        SqliteMemoryRepository(engine, 16), FakeEmbeddingProvider(16), observability.InMemoryRecorder()
    )
    harness = WorkflowHarness(memory=memory)

    baseline = harness.run()
    assert baseline.run.status is RunStatus.SUCCEEDED

    poisoned = harness.run([FaultSpec(kind=FaultKind.MEMORY_POISON, target_agent="research")])
    assert poisoned.run.status is RunStatus.FAILED

    # 1. The poisoned version is marked injected (on the event and on the stored version).
    save = next(e for e in poisoned.of(EventType.MEMORY_SAVE) if e.input_payload and e.input_payload["fact_key"] == KEY)
    assert save.is_injected and "injected" in save.flags
    sandbox = scope_for(poisoned.run)
    assert sandbox == Scope(project_id="demo", user_id=f"sandbox-{poisoned.run.run_id}")
    (hit,) = [r for r in memory.search(sandbox, "Volta X1 range_km", limit=10) if r.fact.fact_key == KEY]
    assert hit.fact.content == "Volta X1 range_km: 40"
    assert hit.fact.metadata["injected"] is True and hit.fact.metadata["original_content"] == "Volta X1 range_km: 115"
    assert hit.fact.source_event_id == save.event_id

    # 2. A memory_search's caused_by includes the poisoned memory_save.
    consuming = [s for s in poisoned.of(EventType.MEMORY_SEARCH) if save.event_id in s.caused_by_event_ids]
    assert consuming

    # 3. Analysis's agent_completed consumed that search.
    analysis_done = poisoned.one(EventType.AGENT_COMPLETED, "analysis")
    assert {s.event_id for s in consuming} <= set(analysis_done.caused_by_event_ids)

    # 4. The validator named the poisoned fact.
    failed = poisoned.one(EventType.VALIDATION_RESULT, "validator").output_payload["failed_claims"]
    assert {"fact_key": KEY, "expected": "115", "actual": "40"} in failed

    # 5. The baseline scope still holds the correct value, with one version.
    base_scope = scope_for(baseline.run)
    (base_hit,) = [r for r in memory.search(base_scope, "Volta X1 range_km", limit=10) if r.fact.fact_key == KEY]
    assert base_hit.fact.content == "Volta X1 range_km: 115"
    assert len(memory.get_history(base_scope, base_hit.fact.fact_id)) == 1

    # 6. A second healthy baseline run is unchanged by the sandbox run (identical saves, no new versions).
    again = harness.run()
    assert again.run.status is RunStatus.SUCCEEDED
    assert all(e.metadata.get("unchanged") for e in again.of(EventType.MEMORY_SAVE))
