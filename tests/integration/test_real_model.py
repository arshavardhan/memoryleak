"""Real-provider checks (Definition of done): 5 healthy runs pass and 5 memory_poison runs fail
in a row, with the poisoned fact named. Needs LLM_API_KEY (or LLM_BASE_URL for Ollama).

    PYTHONPATH=packages:stubs/backend:tests/support pytest -c tools/agents-dev/pytest.ini -m integration
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import observability
from agent_runtime import OpenAICompatibleChatModel
from memory import DefaultMemoryService, OpenAIEmbeddingProvider, SqliteMemoryRepository
from ml_testing import WorkflowHarness, sqlite_engine
from shared.models import EventType, FaultKind, FaultSpec, RunStatus
from shared.settings import Settings

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (os.environ.get("LLM_API_KEY") or os.environ.get("LLM_BASE_URL")),
        reason="needs LLM_API_KEY or LLM_BASE_URL",
    ),
]


@pytest.fixture(scope="module")
def harness(tmp_path_factory: pytest.TempPathFactory) -> WorkflowHarness:
    settings = Settings()
    db: Path = tmp_path_factory.mktemp("ml") / "memoryleak.db"
    engine = sqlite_engine(str(db), settings.EMBEDDING_DIMENSIONS)
    memory = DefaultMemoryService(
        SqliteMemoryRepository(engine, settings.EMBEDDING_DIMENSIONS),
        OpenAIEmbeddingProvider.from_settings(settings),
        observability.InMemoryRecorder(),
    )
    return WorkflowHarness(memory=memory, chat=OpenAICompatibleChatModel.from_settings(settings))


def test_five_healthy_runs_pass_in_a_row(harness: WorkflowHarness) -> None:
    for i in range(5):
        r = harness.run()
        verdict = r.one(EventType.VALIDATION_RESULT).output_payload if r.of(EventType.VALIDATION_RESULT) else None
        assert r.run.status is RunStatus.SUCCEEDED, f"healthy run {i + 1} failed: {verdict}"
        assert all(c.usage is None or c.usage.total_tokens for c in r.of(EventType.LLM_CALL))


def test_five_poisoned_runs_fail_in_a_row_naming_the_fact(harness: WorkflowHarness) -> None:
    for i in range(5):
        r = harness.run([FaultSpec(kind=FaultKind.MEMORY_POISON, target_agent="research")])
        assert r.run.status is RunStatus.FAILED, f"poisoned run {i + 1} passed"
        failed = r.one(EventType.VALIDATION_RESULT).output_payload["failed_claims"]
        assert {"fact_key": "scooter:volta-x1:range_km", "expected": "115", "actual": "40"} in failed
