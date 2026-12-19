"""Alembic environment. Normally driven by `event_store.migrate.migrate(engine, dims)`, which passes
the connection; `alembic upgrade head` from the repo root also works (uses Settings)."""

from __future__ import annotations

from alembic import context

config = context.config
connection = config.attributes.get("connection")

if connection is None:  # command-line use
    from event_store.engine import create_engine_for, write_transaction
    from shared.settings import Settings

    settings = Settings()
    config.attributes["embedding_dimensions"] = settings.EMBEDDING_DIMENSIONS
    with write_transaction(create_engine_for(settings)) as conn:
        context.configure(connection=conn, target_metadata=None, render_as_batch=True)
        context.run_migrations()
else:
    context.configure(connection=connection, target_metadata=None, render_as_batch=True)
    context.run_migrations()
