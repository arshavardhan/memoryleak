"""In-process MemoryRepository. Same interface; `is_fallback = True`; never durable.

Used only when MEMORY_BACKEND=in_memory (and by unit tests).
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from memory.ranking import tokenize
from memory.scope import scope_key
from shared.models import FactSummary, FactVersion, MemoryActivity, Scope, VersionMeta


@dataclass
class _Fact:
    fact_id: UUID
    fact_key: str
    versions: list[FactVersion] = field(default_factory=list)
    embeddings: dict[UUID, list[float]] = field(default_factory=dict)
    active_version_id: UUID | None = None


def _cosine(a: list[float], b: list[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)


class InMemoryMemoryRepository:
    is_fallback = True

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._facts: dict[str, dict[str, _Fact]] = {}
        self._activities: list[MemoryActivity] = []

    def _scope(self, scope: Scope) -> dict[str, _Fact]:
        return self._facts.setdefault(scope_key(scope), {})

    @staticmethod
    def _view(fact: _Fact, version: FactVersion) -> FactVersion:
        return version.model_copy(update={"is_active": version.version_id == fact.active_version_id})

    def upsert_version(
        self, scope: Scope, fact_key: str, content: str, embedding: list[float], meta: VersionMeta
    ) -> FactVersion:
        with self._lock:
            facts = self._scope(scope)
            fact = facts.get(fact_key) or _Fact(fact_id=uuid4(), fact_key=fact_key)
            facts[fact_key] = fact
            now = datetime.now(UTC)
            version = FactVersion(
                fact_id=fact.fact_id,
                version_id=uuid4(),
                fact_key=fact_key,
                version=len(fact.versions) + 1,
                content=content,
                metadata=dict(meta.metadata),
                is_active=True,
                created_by_agent=meta.created_by_agent,
                source_run_id=meta.source_run_id,
                source_event_id=meta.source_event_id,
                embedding_model=meta.embedding_model,
                created_at=now,
            )
            fact.versions.append(version)
            fact.embeddings[version.version_id] = list(embedding)
            fact.active_version_id = version.version_id
            self._activities.append(
                MemoryActivity(
                    id=uuid4(),
                    project_id=scope.project_id,
                    user_id=scope.user_id,
                    activity_type="save",
                    run_id=meta.source_run_id,
                    event_id=meta.source_event_id,
                    agent_name=meta.created_by_agent,
                    fact_version_ids=[version.version_id],
                    created_at=now,
                )
            )
            return version

    def _active(self, scope: Scope) -> list[tuple[_Fact, FactVersion]]:
        out = []
        for fact in self._scope(scope).values():
            for v in fact.versions:
                if v.version_id == fact.active_version_id:
                    out.append((fact, v))
        return out

    def active_version(self, scope: Scope, fact_key: str) -> FactVersion | None:
        fact = self._scope(scope).get(fact_key)
        if fact is None:
            return None
        return next((self._view(fact, v) for v in fact.versions if v.version_id == fact.active_version_id), None)

    def vector_search(self, scope: Scope, embedding: list[float], k: int) -> list[tuple[FactVersion, int]]:
        scored = sorted(
            self._active(scope),
            key=lambda fv: (-_cosine(embedding, fv[0].embeddings[fv[1].version_id]), fv[1].fact_key),
        )
        return [(self._view(f, v), i) for i, (f, v) in enumerate(scored[:k], start=1)]

    def keyword_search(self, scope: Scope, query: str, k: int) -> list[tuple[FactVersion, int]]:
        terms = set(tokenize(query))
        if not terms:
            return []
        scored = []
        for f, v in self._active(scope):
            hits = sum(1 for t in tokenize(v.content) if t in terms)
            if hits:
                scored.append((hits, f, v))
        scored.sort(key=lambda t: (-t[0], t[2].fact_key))
        return [(self._view(f, v), i) for i, (_, f, v) in enumerate(scored[:k], start=1)]

    def history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]:
        for fact in self._scope(scope).values():
            if fact.fact_id == fact_id:
                return [self._view(fact, v) for v in sorted(fact.versions, key=lambda v: -v.version)]
        return []

    def similarities(self, scope: Scope, embedding: list[float], version_ids: list[UUID]) -> dict[UUID, float]:
        wanted = set(version_ids)
        out: dict[UUID, float] = {}
        for fact in self._scope(scope).values():
            for vid, vector in fact.embeddings.items():
                if vid in wanted:
                    out[vid] = round(_cosine(embedding, vector), 6)
        return out

    def list_facts(self, scope: Scope, key_contains: str | None, limit: int) -> list[FactSummary]:
        with self._lock:
            out = []
            for fact in self._scope(scope).values():
                if key_contains and key_contains.lower() not in fact.fact_key.lower():
                    continue
                active = next(v for v in fact.versions if v.version_id == fact.active_version_id)
                out.append(
                    FactSummary(
                        fact=self._view(fact, active), versions=len(fact.versions), updated_at=active.created_at
                    )
                )
        out.sort(key=lambda f: (-f.updated_at.timestamp(), f.fact.fact_key))
        return out[:limit]

    def activities(self, run_id: UUID) -> list[MemoryActivity]:
        with self._lock:
            return [a for a in self._activities if a.run_id == run_id]

    def log_activity(self, activity: MemoryActivity) -> None:
        with self._lock:
            self._activities.append(activity)
