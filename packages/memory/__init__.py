"""MEMORY LEAK's own memory engine: scoped, versioned facts, hybrid search, traced activity."""

from __future__ import annotations

from sqlalchemy import Engine

from memory.embeddings import FakeEmbeddingProvider, OpenAIEmbeddingProvider
from memory.errors import EmbeddingError, MemoryValidationError
from memory.ranking import reciprocal_rank_fusion
from memory.scope import scope_key
from memory.service import DefaultMemoryService
from memory.storage import InMemoryMemoryRepository, SqliteMemoryRepository, memory_ddl
from shared.ports import EmbeddingProvider, EventRecorder, MemoryRepository
from shared.settings import Settings


def make_memory_service(
    settings: Settings, engine: Engine, recorder: EventRecorder, embedder: EmbeddingProvider | None = None
) -> DefaultMemoryService:
    """Called by the composition root. Picks storage from MEMORY_BACKEND; `embedder` defaults to the
    OpenAI-compatible adapter (tests inject a fake)."""
    repo: MemoryRepository
    if settings.MEMORY_BACKEND == "in_memory":
        repo = InMemoryMemoryRepository()
    else:
        repo = SqliteMemoryRepository(engine, settings.EMBEDDING_DIMENSIONS)
    return DefaultMemoryService(repo, embedder or OpenAIEmbeddingProvider.from_settings(settings), recorder)


__all__ = [
    "DefaultMemoryService",
    "EmbeddingError",
    "FakeEmbeddingProvider",
    "InMemoryMemoryRepository",
    "MemoryValidationError",
    "OpenAIEmbeddingProvider",
    "SqliteMemoryRepository",
    "make_memory_service",
    "memory_ddl",
    "reciprocal_rank_fusion",
    "scope_key",
]
