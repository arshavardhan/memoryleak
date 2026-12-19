"""Run control columns on runs (ADR 0005): cancel request and heartbeat. Additive.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE runs ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE runs ADD COLUMN heartbeat_at TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE runs DROP COLUMN heartbeat_at")
    op.execute("ALTER TABLE runs DROP COLUMN cancel_requested")
