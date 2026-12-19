"""DefaultMemoryService: scoped, versioned facts with hybrid search and traced activity."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import observability
from memory.errors import EmbeddingError
from memory.ranking import CANDIDATES, reciprocal_rank_fusion
from memory.scope import validate_fact, validate_query, validate_scope
from shared.models import EventType, FactVersion, MemoryActivity, Scope, SearchResult, VersionMeta
from shared.ports import EmbeddingProvider, EventRecorder, MemoryRepository


def _trace_ids() -> tuple[UUID | None, str | None]:
    ctx = observability.current_context()
    if ctx is None:
        return None, None
    agent = ctx.current_agent
    return ctx.run_id, agent.agent_name if agent else None


class DefaultMemoryService:
    """Implements `MemoryService`.

    `recorder` is accepted per the contract; events are recorded through the active trace
    context (`observability.span`), which carries the run's recorder.
    """

    def __init__(self, repo: MemoryRepository, embedder: EmbeddingProvider, recorder: EventRecorder) -> None:
        self._repo = repo
        self._embedder = embedder
        self._recorder = recorder

    @property
    def is_fallback(self) -> bool:
        return bool(getattr(self._repo, "is_fallback", False))

    def _embed_one(self, text: str) -> list[float]:
        try:
            vectors = self._embedder.embed([text])
        except EmbeddingError:
            raise
        except Exception as exc:  # any adapter failure is an embedding failure, never silent
            raise EmbeddingError(f"embedding failed: {type(exc).__name__}: {exc}") from exc
        if len(vectors) != 1 or len(vectors[0]) != self._embedder.dimensions:
            raise EmbeddingError("embedding provider returned an unexpected shape")
        return vectors[0]

    # ------------------------------------------------------------------- save

    def save_fact(
        self, scope: Scope, fact_key: str, content: str, metadata: dict[str, Any] | None = None
    ) -> FactVersion:
        validate_scope(scope)
        validate_fact(fact_key, content, metadata)
        run_id, agent = _trace_ids()
        with observability.span(
            EventType.MEMORY_SAVE,
            input={"scope": scope.model_dump(), "fact_key": fact_key, "content": content, "metadata": metadata or {}},
        ) as sp:
            active = self._repo.active_version(scope, fact_key)
            if active is not None and active.content == content:
                sp.update_metadata(unchanged=True)
                self._repo.log_activity(
                    MemoryActivity(
                        id=uuid4(),
                        project_id=scope.project_id,
                        user_id=scope.user_id,
                        activity_type="save",
                        run_id=run_id,
                        event_id=sp.event_id,
                        agent_name=agent,
                        fact_version_ids=[active.version_id],
                        ranking=[{"unchanged": True}],
                        created_at=datetime.now(UTC),
                    )
                )
                sp.set_output(_save_output(active))
                return active
            embedding = self._embed_one(content)
            version = self._repo.upsert_version(
                scope,
                fact_key,
                content,
                embedding,
                VersionMeta(
                    created_by_agent=agent,
                    source_run_id=run_id,
                    source_event_id=sp.event_id,
                    embedding_model=self._embedder.model_name,
                    metadata=metadata or {},
                ),
            )
            sp.set_output(_save_output(version))
            return version

    # ----------------------------------------------------------------- search

    def search(self, scope: Scope, query: str, limit: int = 5) -> list[SearchResult]:
        validate_scope(scope)
        validate_query(query, limit)
        run_id, agent = _trace_ids()
        with observability.span(
            EventType.MEMORY_SEARCH, input={"scope": scope.model_dump(), "query": query, "limit": limit}
        ) as sp:
            embedding = self._embed_one(query)
            vector = self._repo.vector_search(scope, embedding, CANDIDATES)
            keyword = self._repo.keyword_search(scope, query, CANDIDATES)
            results = reciprocal_rank_fusion(vector, keyword, limit)
            sp.add_caused_by(r.fact.source_event_id for r in results if r.fact.source_event_id is not None)
            ranking = [
                {
                    "version_id": str(r.fact.version_id),
                    "fact_key": r.fact.fact_key,
                    "score": r.score,
                    "vector_rank": r.vector_rank,
                    "keyword_rank": r.keyword_rank,
                }
                for r in results
            ]
            self._repo.log_activity(
                MemoryActivity(
                    id=uuid4(),
                    project_id=scope.project_id,
                    user_id=scope.user_id,
                    activity_type="search",
                    run_id=run_id,
                    event_id=sp.event_id,
                    agent_name=agent,
                    query=query,
                    fact_version_ids=[r.fact.version_id for r in results],
                    ranking=ranking,
                    created_at=datetime.now(UTC),
                )
            )
            sp.set_output(
                {
                    "results": [
                        {**row, "version": r.fact.version, "content": r.fact.content}
                        for row, r in zip(ranking, results, strict=True)
                    ]
                }
            )
            return results

    # ---------------------------------------------------------------- history

    def get_history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]:
        validate_scope(scope)
        return self._repo.history(scope, fact_id)


def _save_output(v: FactVersion) -> dict[str, Any]:
    return {
        "fact_id": str(v.fact_id),
        "version_id": str(v.version_id),
        "fact_key": v.fact_key,
        "version": v.version,
        "content": v.content,
    }
