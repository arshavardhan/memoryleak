"""DefaultMemoryService: scoped, versioned facts with hybrid search and traced activity."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import observability
from memory.errors import EmbeddingError, MemoryValidationError
from memory.filters import matches, validate_filter
from memory.ranking import CANDIDATES, reciprocal_rank_fusion
from memory.scope import validate_fact, validate_query, validate_scope
from shared.models import EventType, FactSummary, FactVersion, MemoryActivity, Scope, SearchResult, VersionMeta
from shared.ports import EmbeddingProvider, EventRecorder, MemoryRepository

FILTERED_CANDIDATES = 200  # wider pool when a filter or threshold will drop candidates
BASELINE_USER = "baseline"


def is_forgotten(version: FactVersion, now: datetime) -> bool:
    """Expired (`expires_at` in the past) facts are forgotten: kept for audit, excluded from search."""
    expires = version.metadata.get("expires_at")
    if not expires:
        return False
    try:
        return datetime.fromisoformat(str(expires)) <= now
    except ValueError:
        return False


def _rerank(hits: list[tuple[FactVersion, int]], keep: set[UUID]) -> list[tuple[FactVersion, int]]:
    kept = [fv for fv, _ in hits if fv.version_id in keep]
    return [(fv, i) for i, fv in enumerate(kept, start=1)]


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
        self,
        scope: Scope,
        fact_key: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        *,
        expires_at: datetime | None = None,
    ) -> FactVersion:
        validate_scope(scope)
        validate_fact(fact_key, content, metadata)
        metadata = dict(metadata or {})
        if expires_at is not None:
            if expires_at.tzinfo is None:
                raise MemoryValidationError("expires_at must be timezone-aware")
            metadata["expires_at"] = expires_at.isoformat()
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
            if active is not None:  # "updates" relation (Supermemory-style): new truth, history kept
                metadata.update(relation="updates", updates_version_id=str(active.version_id),
                                previous_content=active.content)  # fmt: skip
            drift = self._baseline_drift(scope, fact_key, content)
            if drift is not None:
                metadata["diverges_from_baseline"] = drift
                sp.update_metadata(diverges_from_baseline=drift)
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
                    metadata=metadata,
                ),
            )
            sp.set_output(_save_output(version))
            return version

    def _baseline_drift(self, scope: Scope, fact_key: str, content: str) -> dict[str, Any] | None:
        """A sandbox save whose value differs from the baseline scope's current value is drift."""
        if not (scope.user_id or "").startswith("sandbox-"):
            return None
        base = self._repo.active_version(Scope(project_id=scope.project_id, user_id=BASELINE_USER), fact_key)
        if base is None or base.content == content:
            return None
        return {"scope": BASELINE_USER, "version_id": str(base.version_id), "content": base.content}

    # ----------------------------------------------------------------- search

    def search(
        self,
        scope: Scope,
        query: str,
        limit: int = 5,
        *,
        filter: dict[str, Any] | None = None,
        threshold: float | None = None,
        include_forgotten: bool = False,
    ) -> list[SearchResult]:
        validate_scope(scope)
        validate_query(query, limit)
        if filter is not None:
            validate_filter(filter)
        if threshold is not None and not 0.0 <= threshold <= 1.0:
            raise MemoryValidationError("threshold must be between 0 and 1")
        run_id, agent = _trace_ids()
        options = {"filter": filter, "threshold": threshold, "include_forgotten": include_forgotten}
        with observability.span(
            EventType.MEMORY_SEARCH,
            input={"scope": scope.model_dump(), "query": query, "limit": limit,
                   **{k: v for k, v in options.items() if v not in (None, False)}},
        ) as sp:  # fmt: skip
            embedding = self._embed_one(query)
            pool = FILTERED_CANDIDATES if filter is not None or threshold is not None else CANDIDATES
            vector = self._repo.vector_search(scope, embedding, pool)
            keyword = self._repo.keyword_search(scope, query, pool)
            now = datetime.now(UTC)
            allowed = {
                fv.version_id
                for fv, _ in [*vector, *keyword]
                if (include_forgotten or not is_forgotten(fv, now)) and (filter is None or matches(filter, fv))
            }
            vector, keyword = _rerank(vector, allowed), _rerank(keyword, allowed)
            fused = reciprocal_rank_fusion(vector, keyword, len(allowed) or 1)
            sims = self._repo.similarities(scope, embedding, [r.fact.version_id for r in fused])
            fused = [r.model_copy(update={"similarity": sims.get(r.fact.version_id)}) for r in fused]
            if threshold is not None:
                fused = [r for r in fused if r.similarity is not None and r.similarity >= threshold]
            results = fused[:limit]
            sp.add_caused_by(r.fact.source_event_id for r in results if r.fact.source_event_id is not None)
            ranking = [
                {
                    "version_id": str(r.fact.version_id),
                    "fact_key": r.fact.fact_key,
                    "score": r.score,
                    "vector_rank": r.vector_rank,
                    "keyword_rank": r.keyword_rank,
                    "similarity": r.similarity,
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

    def list_facts(self, scope: Scope, key_contains: str | None = None, limit: int = 100) -> list[FactSummary]:
        """The memory ledger: active facts in one scope, newest change first."""
        validate_scope(scope)
        if not 1 <= limit <= 500:
            raise MemoryValidationError("limit must be between 1 and 500")
        if key_contains is not None and len(key_contains) > 200:
            raise MemoryValidationError("key filter exceeds 200 characters")
        return self._repo.list_facts(scope, key_contains or None, limit)

    def run_activity(self, run_id: UUID) -> list[MemoryActivity]:
        """Every save and search one run made, in order."""
        return self._repo.activities(run_id)


def _save_output(v: FactVersion) -> dict[str, Any]:
    return {
        "fact_id": str(v.fact_id),
        "version_id": str(v.version_id),
        "fact_key": v.fact_key,
        "version": v.version,
        "content": v.content,
    }
