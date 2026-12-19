"""Human-in-the-loop approval columns on runs (ADR 0004). Additive; existing rows default to 0.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE runs ADD COLUMN require_approval INTEGER NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE runs ADD COLUMN awaiting_approval INTEGER NOT NULL DEFAULT 0")


def downgrade() -> None:
    op.execute("ALTER TABLE runs DROP COLUMN awaiting_approval")
    op.execute("ALTER TABLE runs DROP COLUMN require_approval")
