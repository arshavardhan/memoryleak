"""Recorded savings (ADR 0006): tokens and cost avoided by serving a recorded replay instead of
re-running a run, or by resuming a crashed run instead of repeating its completed steps.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-19
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE savings (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            run_id TEXT NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('replay', 'resume')),
            tokens INTEGER NOT NULL CHECK (tokens >= 0),
            cost_usd REAL,
            created_at TEXT NOT NULL
        )"""
    )
    op.execute("CREATE INDEX ix_savings_project_time ON savings (project_id, created_at)")
    op.execute("CREATE INDEX ix_savings_run ON savings (run_id, kind, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE savings")
