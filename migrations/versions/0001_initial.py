"""Initial schema: runs, events, dependencies, pricing and the memory tables (contract section 7).

Revision ID: 0001
Revises:
Create Date: 2026-12-19
"""

from alembic import context, op

from memory.storage.schema import memory_ddl

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

CORE_DDL = [
    """CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        task TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
        is_sandbox INTEGER NOT NULL,
        faults TEXT NOT NULL DEFAULT '[]',
        started_at TEXT NOT NULL,
        ended_at TEXT,
        root_cause TEXT
    )""",
    "CREATE INDEX ix_runs_project_started ON runs (project_id, started_at)",
    """CREATE TABLE events (
        event_id TEXT PRIMARY KEY,
        schema_version TEXT NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
        project_id TEXT NOT NULL,
        trace_id TEXT NOT NULL,
        sequence INTEGER NOT NULL,
        parent_event_id TEXT,
        caused_by_event_ids TEXT NOT NULL DEFAULT '[]',
        event_type TEXT NOT NULL,
        status TEXT NOT NULL,
        agent_name TEXT,
        node_name TEXT,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        input_payload TEXT,
        output_payload TEXT,
        tool_name TEXT,
        model_name TEXT,
        usage TEXT,
        error_type TEXT,
        error_message TEXT,
        flags TEXT NOT NULL DEFAULT '[]',
        is_injected INTEGER NOT NULL DEFAULT 0,
        metadata TEXT NOT NULL DEFAULT '{}',
        UNIQUE (run_id, sequence)
    )""",
    "CREATE INDEX ix_events_run_sequence ON events (run_id, sequence)",
    """CREATE TABLE event_dependencies (
        event_id TEXT NOT NULL REFERENCES events (event_id) ON DELETE CASCADE,
        depends_on_event_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('parent', 'consumed')),
        PRIMARY KEY (event_id, depends_on_event_id, kind)
    )""",
    "CREATE INDEX ix_event_dependencies_depends_on ON event_dependencies (depends_on_event_id)",
    """CREATE TABLE pricing (
        model_name TEXT PRIMARY KEY,
        input_usd_per_1m REAL NOT NULL,
        output_usd_per_1m REAL NOT NULL,
        version TEXT NOT NULL,
        effective_date TEXT NOT NULL,
        source_url TEXT NOT NULL
    )""",
]


def upgrade() -> None:
    dimensions = int(context.config.attributes["embedding_dimensions"])
    for statement in [*CORE_DDL, *memory_ddl(dimensions)]:
        op.execute(statement)


def downgrade() -> None:
    for table in (
        "memory_activities",
        "memory_fts",
        "memory_vectors",
        "memory_fact_versions",
        "memory_facts",
        "pricing",
        "event_dependencies",
        "events",
        "runs",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")
