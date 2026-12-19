"""Hybrid ranking: Reciprocal Rank Fusion, score = Σ 1/(k + rank), k = 60 (contract section 8)."""

from __future__ import annotations

import re
from uuid import UUID

from shared.models import FactVersion, SearchResult

RRF_K = 60
CANDIDATES = 20
_TOKEN = re.compile(r"\w+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    """Same token rule for FTS queries and the in-memory keyword search."""
    return [t.lower() for t in _TOKEN.findall(text)]


def reciprocal_rank_fusion(
    vector: list[tuple[FactVersion, int]],
    keyword: list[tuple[FactVersion, int]],
    limit: int,
    k: int = RRF_K,
) -> list[SearchResult]:
    facts: dict[UUID, FactVersion] = {}
    vranks: dict[UUID, int] = {}
    kranks: dict[UUID, int] = {}
    for fact, rank in vector:
        facts[fact.version_id] = fact
        vranks.setdefault(fact.version_id, rank)
    for fact, rank in keyword:
        facts[fact.version_id] = fact
        kranks.setdefault(fact.version_id, rank)

    def score(vid: UUID) -> float:
        return sum(1.0 / (k + r) for r in (vranks.get(vid), kranks.get(vid)) if r is not None)

    ordered = sorted(
        facts,
        key=lambda vid: (
            -score(vid),
            min(r for r in (vranks.get(vid), kranks.get(vid)) if r is not None),
            facts[vid].fact_key,
        ),
    )
    return [
        SearchResult(fact=facts[v], score=score(v), vector_rank=vranks.get(v), keyword_rank=kranks.get(v))
        for v in ordered[:limit]
    ]
