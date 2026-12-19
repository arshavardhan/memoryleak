"""MemoryRepository on the shared SQLite file (sqlite-vec + FTS5).

Writes use `write_transaction` (BEGIN IMMEDIATE) on the one engine the backend injects.

Every query filters by scope in SQL: the vec0 `scope_key` partition key, and WHERE clauses on
`project_id`/`user_id`/`scope_key` elsewhere. All SQL is parameterised.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import sqlite_vec
from sqlalchemy import Connection, Engine, text

from event_store.engine import write_transaction
from memory.ranking import tokenize
from memory.scope import scope_key
from shared.models import FactSummary, FactVersion, MemoryActivity, Scope, VersionMeta

_VERSION_COLUMNS = """
    v.id AS version_id, v.rowid AS version_rowid, v.fact_id, v.version, v.content, v.metadata,
    v.embedding_model, v.created_by_agent, v.source_run_id, v.source_event_id, v.created_at,
    f.fact_key, (f.active_version_id = v.id) AS is_active
"""
_IN_SCOPE = "f.project_id = :project_id AND ifnull(f.user_id, '') = :user_id"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _uuid(value: Any) -> UUID | None:
    return UUID(value) if value else None


def _row_to_version(row: Any) -> FactVersion:
    m = row._mapping
    return FactVersion(
        fact_id=UUID(m["fact_id"]),
        version_id=UUID(m["version_id"]),
        fact_key=m["fact_key"],
        version=m["version"],
        content=m["content"],
        metadata=json.loads(m["metadata"] or "{}"),
        is_active=bool(m["is_active"]),
        created_by_agent=m["created_by_agent"],
        source_run_id=_uuid(m["source_run_id"]),
        source_event_id=_uuid(m["source_event_id"]),
        embedding_model=m["embedding_model"],
        created_at=datetime.fromisoformat(m["created_at"]),
    )


def _scope_params(scope: Scope) -> dict[str, str]:
    return {"project_id": scope.project_id, "user_id": scope.user_id or "", "scope_key": scope_key(scope)}


def fts_query(query: str) -> str:
    """Quote every token and OR them: user text never reaches FTS5 syntax."""
    return " OR ".join(f'"{t}"' for t in tokenize(query))


class SqliteMemoryRepository:
    is_fallback = False

    def __init__(self, engine: Engine, dimensions: int) -> None:
        self._engine = engine
        self._dimensions = dimensions

    # ------------------------------------------------------------------ writes

    def upsert_version(
        self, scope: Scope, fact_key: str, content: str, embedding: list[float], meta: VersionMeta
    ) -> FactVersion:
        if len(embedding) != self._dimensions:
            raise ValueError(f"embedding has {len(embedding)} dimensions, table expects {self._dimensions}")
        params = _scope_params(scope)
        now = _now()
        with write_transaction(self._engine) as c:
            row = c.execute(
                text(
                    "SELECT id, active_version_id FROM memory_facts "
                    "WHERE project_id = :project_id AND ifnull(user_id, '') = :user_id AND fact_key = :fact_key"
                ),
                {**params, "fact_key": fact_key},
            ).first()
            if row is None:
                fact_id, previous = str(uuid4()), None
                c.execute(
                    text(
                        "INSERT INTO memory_facts (id, project_id, user_id, fact_key, active_version_id, "
                        "created_at, updated_at) VALUES (:id, :project_id, :uid, :fact_key, NULL, :now, :now)"
                    ),
                    {**params, "id": fact_id, "uid": scope.user_id, "fact_key": fact_key, "now": now},
                )
            else:
                fact_id, previous = row[0], row[1]
            version: int = c.execute(
                text("SELECT coalesce(max(version), 0) + 1 FROM memory_fact_versions WHERE fact_id = :f"),
                {"f": fact_id},
            ).scalar_one()
            rowid: int = c.execute(text("SELECT coalesce(max(rowid), 0) + 1 FROM memory_fact_versions")).scalar_one()
            version_id = str(uuid4())
            c.execute(
                text(
                    "INSERT INTO memory_fact_versions (id, rowid, fact_id, version, content, metadata, "
                    "embedding_model, created_by_agent, source_run_id, source_event_id, created_at) "
                    "VALUES (:id, :rowid, :fact_id, "
                    ":version, :content, :metadata, :model, :agent, :run, :event, :now)"
                ),
                {
                    "id": version_id,
                    "rowid": rowid,
                    "fact_id": fact_id,
                    "version": version,
                    "content": content,
                    "metadata": json.dumps(meta.metadata),
                    "model": meta.embedding_model,
                    "agent": meta.created_by_agent,
                    "run": str(meta.source_run_id) if meta.source_run_id else None,
                    "event": str(meta.source_event_id) if meta.source_event_id else None,
                    "now": now,
                },
            )
            c.execute(
                text(
                    "INSERT INTO memory_vectors (version_rowid, embedding, scope_key, is_active) "
                    "VALUES (:rowid, :embedding, :scope_key, 1)"
                ),
                {
                    "rowid": rowid,
                    "embedding": sqlite_vec.serialize_float32(embedding),
                    "scope_key": params["scope_key"],
                },
            )
            c.execute(
                text("INSERT INTO memory_fts (content, version_id, scope_key) VALUES (:content, :vid, :scope_key)"),
                {"content": content, "vid": version_id, "scope_key": params["scope_key"]},
            )
            if previous is not None:
                c.execute(
                    text(
                        "UPDATE memory_vectors SET is_active = 0 WHERE version_rowid = "
                        "(SELECT rowid FROM memory_fact_versions WHERE id = :prev)"
                    ),
                    {"prev": previous},
                )
            c.execute(
                text("UPDATE memory_facts SET active_version_id = :vid, updated_at = :now WHERE id = :fact_id"),
                {"vid": version_id, "now": now, "fact_id": fact_id},
            )
            self._insert_activity(
                c,
                MemoryActivity(
                    id=uuid4(),
                    project_id=scope.project_id,
                    user_id=scope.user_id,
                    activity_type="save",
                    run_id=meta.source_run_id,
                    event_id=meta.source_event_id,
                    agent_name=meta.created_by_agent,
                    fact_version_ids=[UUID(version_id)],
                    created_at=datetime.fromisoformat(now),
                ),
            )
            stored = c.execute(
                text(
                    f"SELECT {_VERSION_COLUMNS} FROM memory_fact_versions v JOIN memory_facts f ON f.id = v.fact_id "
                    "WHERE v.id = :vid"
                ),
                {"vid": version_id},
            ).one()
        return _row_to_version(stored)

    def log_activity(self, activity: MemoryActivity) -> None:
        with write_transaction(self._engine) as c:
            self._insert_activity(c, activity)

    @staticmethod
    def _insert_activity(c: Connection, a: MemoryActivity) -> None:
        c.execute(
            text(
                "INSERT INTO memory_activities (id, project_id, user_id, activity_type, run_id, event_id, agent_name, "
                "query, fact_version_ids, ranking, created_at) VALUES (:id, :project_id, :user_id, :type, :run_id, "
                ":event_id, :agent, :query, :ids, :ranking, :created_at)"
            ),
            {
                "id": str(a.id),
                "project_id": a.project_id,
                "user_id": a.user_id,
                "type": a.activity_type,
                "run_id": str(a.run_id) if a.run_id else None,
                "event_id": str(a.event_id) if a.event_id else None,
                "agent": a.agent_name,
                "query": a.query,
                "ids": json.dumps([str(i) for i in a.fact_version_ids]),
                "ranking": json.dumps(a.ranking),
                "created_at": a.created_at.isoformat(),
            },
        )

    # ------------------------------------------------------------------- reads

    def active_version(self, scope: Scope, fact_key: str) -> FactVersion | None:
        with self._engine.connect() as c:
            row = c.execute(
                text(
                    f"SELECT {_VERSION_COLUMNS} FROM memory_facts f JOIN memory_fact_versions v "
                    f"ON v.id = f.active_version_id WHERE {_IN_SCOPE} AND f.fact_key = :fact_key"
                ),
                {**_scope_params(scope), "fact_key": fact_key},
            ).first()
        return _row_to_version(row) if row is not None else None

    def vector_search(self, scope: Scope, embedding: list[float], k: int) -> list[tuple[FactVersion, int]]:
        params = _scope_params(scope)
        with self._engine.connect() as c:
            hits = c.execute(
                text(
                    "SELECT version_rowid, distance FROM memory_vectors WHERE embedding MATCH :embedding "
                    "AND k = :k AND scope_key = :scope_key AND is_active = 1 ORDER BY distance"
                ),
                {"embedding": sqlite_vec.serialize_float32(embedding), "k": k, "scope_key": params["scope_key"]},
            ).all()
            return self._versions_by_rowid(c, params, [h[0] for h in hits])

    def keyword_search(self, scope: Scope, query: str, k: int) -> list[tuple[FactVersion, int]]:
        match = fts_query(query)
        if not match:
            return []
        params = _scope_params(scope)
        with self._engine.connect() as c:
            rows = c.execute(
                text(
                    f"SELECT {_VERSION_COLUMNS}, bm25(memory_fts) AS score FROM memory_fts "
                    "JOIN memory_facts f ON f.active_version_id = memory_fts.version_id "
                    "JOIN memory_fact_versions v ON v.id = f.active_version_id "
                    f"WHERE memory_fts MATCH :match AND memory_fts.scope_key = :scope_key AND {_IN_SCOPE} "
                    "ORDER BY score, f.fact_key LIMIT :k"
                ),
                {**params, "match": match, "k": k},
            ).all()
        return [(_row_to_version(r), i) for i, r in enumerate(rows, start=1)]

    def history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]:
        with self._engine.connect() as c:
            rows = c.execute(
                text(
                    f"SELECT {_VERSION_COLUMNS} FROM memory_fact_versions v JOIN memory_facts f ON f.id = v.fact_id "
                    f"WHERE f.id = :fact_id AND {_IN_SCOPE} ORDER BY v.version DESC"
                ),
                {**_scope_params(scope), "fact_id": str(fact_id)},
            ).all()
        return [_row_to_version(r) for r in rows]

    def list_facts(self, scope: Scope, key_contains: str | None, limit: int) -> list[FactSummary]:
        where = f"{_IN_SCOPE}"
        params: dict[str, Any] = {**_scope_params(scope), "limit": limit}
        if key_contains:
            where += " AND instr(lower(f.fact_key), lower(:needle)) > 0"
            params["needle"] = key_contains
        with self._engine.connect() as c:
            rows = c.execute(
                text(
                    f"SELECT {_VERSION_COLUMNS}, (SELECT count(*) FROM memory_fact_versions x WHERE x.fact_id = f.id) "
                    "AS n_versions, f.updated_at AS fact_updated FROM memory_facts f "
                    f"JOIN memory_fact_versions v ON v.id = f.active_version_id WHERE {where} "
                    "ORDER BY f.updated_at DESC, f.fact_key LIMIT :limit"
                ),
                params,
            ).all()
        return [
            FactSummary(
                fact=_row_to_version(r), versions=int(r.n_versions), updated_at=datetime.fromisoformat(r.fact_updated)
            )
            for r in rows
        ]

    def activities(self, run_id: UUID) -> list[MemoryActivity]:
        with self._engine.connect() as c:
            rows = c.execute(
                text("SELECT * FROM memory_activities WHERE run_id = :r ORDER BY created_at, rowid"),
                {"r": str(run_id)},
            ).mappings()
            return [
                MemoryActivity(
                    id=UUID(m["id"]),
                    project_id=m["project_id"],
                    user_id=m["user_id"],
                    activity_type=m["activity_type"],
                    run_id=UUID(m["run_id"]) if m["run_id"] else None,
                    event_id=UUID(m["event_id"]) if m["event_id"] else None,
                    agent_name=m["agent_name"],
                    query=m["query"],
                    fact_version_ids=[UUID(i) for i in json.loads(m["fact_version_ids"] or "[]")],
                    ranking=json.loads(m["ranking"] or "[]"),
                    created_at=datetime.fromisoformat(m["created_at"]),
                )
                for m in rows
            ]

    def similarities(self, scope: Scope, embedding: list[float], version_ids: list[UUID]) -> dict[UUID, float]:
        if not version_ids:
            return {}
        params = _scope_params(scope)
        marks = ", ".join(f":v{i}" for i in range(len(version_ids)))
        with self._engine.connect() as c:
            rows = c.execute(
                text(
                    "SELECT v.id, 1 - vec_distance_cosine(mv.embedding, :embedding) FROM memory_vectors mv "
                    "JOIN memory_fact_versions v ON v.rowid = mv.version_rowid "
                    "JOIN memory_facts f ON f.id = v.fact_id "
                    f"WHERE mv.scope_key = :scope_key AND v.id IN ({marks}) AND {_IN_SCOPE}"
                ),
                {
                    **params,
                    "embedding": sqlite_vec.serialize_float32(embedding),
                    **{f"v{i}": str(v) for i, v in enumerate(version_ids)},
                },
            ).all()
        return {UUID(r[0]): round(float(r[1]), 6) for r in rows}

    @staticmethod
    def _versions_by_rowid(c: Connection, params: dict[str, str], rowids: list[int]) -> list[tuple[FactVersion, int]]:
        if not rowids:
            return []
        marks = ", ".join(f":r{i}" for i in range(len(rowids)))
        rows = c.execute(
            text(
                f"SELECT {_VERSION_COLUMNS} FROM memory_fact_versions v JOIN memory_facts f ON f.id = v.fact_id "
                f"WHERE v.rowid IN ({marks}) AND f.active_version_id = v.id AND {_IN_SCOPE}"
            ),
            {**params, **{f"r{i}": r for i, r in enumerate(rowids)}},
        ).all()
        by_rowid = {r._mapping["version_rowid"]: _row_to_version(r) for r in rows}
        ordered = [by_rowid[r] for r in rowids if r in by_rowid]
        return [(v, i) for i, v in enumerate(ordered, start=1)]
