"""Run the Alembic migrations in `migrations/` on an engine (idempotent: upgrade to head)."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine

from event_store.engine import write_transaction

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def _config(dimensions: int) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.attributes["embedding_dimensions"] = dimensions
    return cfg


def migrate(engine: Engine, embedding_dimensions: int) -> None:
    cfg = _config(embedding_dimensions)
    with write_transaction(engine) as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def head_revision() -> str | None:
    return ScriptDirectory.from_config(_config(1)).get_current_head()
