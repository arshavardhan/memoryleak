"""DDL for the memory tables (contract section 7).

One source: the backend's Alembic migration should execute `memory_ddl(settings.EMBEDDING_DIMENSIONS)`
(op.execute for each statement) rather than re-typing it. Tests use it on a temporary file.
"""

from __future__ import annotations


def memory_ddl(dimensions: int) -> list[str]:
    if dimensions <= 0:
        raise ValueError("dimensions must be positive")
    return [
        """CREATE TABLE IF NOT EXISTS memory_facts (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            user_id TEXT,
            fact_key TEXT NOT NULL,
            active_version_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_memory_facts_scope_key "
        "ON memory_facts (project_id, ifnull(user_id, ''), fact_key)",
        """CREATE TABLE IF NOT EXISTS memory_fact_versions (
            id TEXT PRIMARY KEY,
            rowid INTEGER NOT NULL UNIQUE,
            fact_id TEXT NOT NULL REFERENCES memory_facts (id),
            version INTEGER NOT NULL,
            content TEXT NOT NULL,
            metadata TEXT NOT NULL DEFAULT '{}',
            embedding_model TEXT,
            created_by_agent TEXT,
            source_run_id TEXT,
            source_event_id TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (fact_id, version)
        )""",
        f"""CREATE VIRTUAL TABLE IF NOT EXISTS memory_vectors USING vec0(
            version_rowid integer primary key,
            embedding float[{int(dimensions)}],
            scope_key text partition key,
            is_active integer
        )""",
        "CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(content, version_id UNINDEXED, scope_key UNINDEXED)",
        """CREATE TABLE IF NOT EXISTS memory_activities (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            user_id TEXT,
            activity_type TEXT NOT NULL CHECK (activity_type IN ('save', 'search')),
            run_id TEXT,
            event_id TEXT,
            agent_name TEXT,
            query TEXT,
            fact_version_ids TEXT NOT NULL DEFAULT '[]',
            ranking TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS ix_memory_activities_scope ON memory_activities (project_id, user_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_memory_activities_run ON memory_activities (run_id)",
    ]
