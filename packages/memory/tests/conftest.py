from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import observability
from memory import DefaultMemoryService, FakeEmbeddingProvider, InMemoryMemoryRepository, SqliteMemoryRepository
from ml_testing import sqlite_engine

DIMS = 16


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    eng = sqlite_engine(str(tmp_path / "memoryleak.db"), DIMS)
    yield eng
    eng.dispose()


@pytest.fixture
def embedder() -> FakeEmbeddingProvider:
    return FakeEmbeddingProvider(DIMS)


@pytest.fixture
def sqlite_repo(engine: Any) -> SqliteMemoryRepository:
    return SqliteMemoryRepository(engine, DIMS)


@pytest.fixture
def service(sqlite_repo: SqliteMemoryRepository, embedder: FakeEmbeddingProvider) -> DefaultMemoryService:
    return DefaultMemoryService(sqlite_repo, embedder, observability.InMemoryRecorder())


@pytest.fixture(params=["sqlite", "in_memory"])
def any_service(request: pytest.FixtureRequest, engine: Any, embedder: FakeEmbeddingProvider) -> DefaultMemoryService:
    repo = SqliteMemoryRepository(engine, DIMS) if request.param == "sqlite" else InMemoryMemoryRepository()
    return DefaultMemoryService(repo, embedder, observability.InMemoryRecorder())
