"""Setup and diagnostics used by the CLI (`init`, `doctor`) and the demo reset script."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from sqlalchemy import text

from app_core.auth import create_token, read_token
from app_core.models import Check, InitReport
from event_store import (
    SqlPricingRepository,
    build_engine,
    create_engine_for,
    current_revision,
    head_revision,
    load_pricing,
    migrate,
    write_transaction,
)
from shared.settings import Settings

WEB_DIST = Path(__file__).resolve().parents[2] / "apps" / "web" / "dist"


def initialize(settings: Settings, *, rotate_token: bool = False) -> InitReport:
    """Create the home (700), the token (600), the database (migrated) and seed filled-in prices."""
    home = settings.ensure_home()
    _, created = create_token(settings, rotate=rotate_token)
    engine = create_engine_for(settings)
    try:
        migrate(engine, settings.EMBEDDING_DIMENSIONS)
        prices = load_pricing()
        repo = SqlPricingRepository(engine)
        for p in prices:
            repo.upsert(p)
        return InitReport(
            home=str(home),
            database=str(settings.database_path),
            token_created=created,
            schema_revision=current_revision(engine),
            pricing_seeded=len(prices),
        )
    finally:
        engine.dispose()


def doctor(settings: Settings) -> list[Check]:
    checks = [
        Check(
            name="python",
            ok=sys.version_info >= (3, 11),
            detail=sys.version.split()[0],
            fix="Install Python 3.11 or newer.",
        )
    ]
    con = sqlite3.connect(":memory:")
    try:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        checks.append(Check(name="fts5", ok=True, detail=f"SQLite {sqlite3.sqlite_version}"))
    except sqlite3.Error as exc:
        checks.append(Check(name="fts5", ok=False, detail=str(exc), fix="Use a Python build whose SQLite has FTS5."))
    finally:
        con.close()
    try:
        import sqlite_vec

        con = sqlite3.connect(":memory:")
        con.enable_load_extension(True)
        sqlite_vec.load(con)
        ver = con.execute("SELECT vec_version()").fetchone()[0]
        con.close()
        checks.append(Check(name="sqlite-vec", ok=True, detail=str(ver)))
    except Exception as exc:
        checks.append(
            Check(
                name="sqlite-vec",
                ok=False,
                detail=f"{type(exc).__name__}: {exc}",
                fix="pip install 'sqlite-vec>=0.1.6' and use a Python whose sqlite3 allows load_extension.",
            )
        )
    checks.append(
        Check(
            name="token",
            ok=read_token(settings) is not None,
            detail=str(settings.token_path),
            fix="Run `memoryleak init`.",
        )
    )
    if settings.database_path.exists():
        engine = build_engine(settings.database_path)
        try:
            rev, head = current_revision(engine), head_revision()
            checks.append(
                Check(
                    name="database",
                    ok=rev == head,
                    detail=f"{settings.database_path} (schema {rev}, head {head})",
                    fix=None if rev == head else "Run `memoryleak init` to migrate.",
                )
            )
        finally:
            engine.dispose()
    else:
        checks.append(
            Check(name="database", ok=False, detail=f"{settings.database_path} missing", fix="Run `memoryleak init`.")
        )
    checks.append(
        Check(
            name="llm",
            ok=settings.llm_configured,
            detail=f"chat={settings.CHAT_MODEL} embeddings={settings.EMBEDDING_MODEL} "
            f"base_url={settings.LLM_BASE_URL or 'OpenAI default'}",
            fix=None
            if settings.llm_configured
            else "Set LLM_API_KEY in .env, or LLM_BASE_URL=http://localhost:11434/v1 for Ollama.",
        )
    )
    if settings.llm_configured:
        from agent_runtime.resilience import ModelPreflight

        probe = ModelPreflight(
            settings.LLM_BASE_URL,
            settings.api_key,
            settings.CHAT_MODEL,
            settings.EMBEDDING_MODEL,
            fallback_model=settings.FALLBACK_CHAT_MODEL,
        )
        try:
            probe()
            checks.append(
                Check(
                    name="model server",
                    ok=True,
                    detail="; ".join(probe.warnings) or f"{probe.base_url}: models available",
                )
            )
        except Exception as exc:
            checks.append(
                Check(name="model server", ok=False, detail=str(exc), fix="Start the model server and pull the models.")
            )
    built = (WEB_DIST / "index.html").exists()
    checks.append(
        Check(
            name="dashboard",
            ok=built,
            detail=str(WEB_DIST),
            fix=None if built else "cd apps/web && npm ci && npm run build",
        )
    )
    return checks


def reset_demo(settings: Settings, project_id: str | None = None) -> dict[str, int]:
    """Delete the project's runs, events and `sandbox-*` memory scopes; keep the `baseline` scope."""
    project = project_id or settings.DEFAULT_PROJECT_ID
    sandbox = {"p": project, "like": "sandbox-%", "scope_like": f"{project}:sandbox-%"}
    engine = create_engine_for(settings)
    counts: dict[str, int] = {}
    try:
        with write_transaction(engine) as c:
            version_rows = c.execute(
                text(
                    "SELECT v.id, v.rowid FROM memory_fact_versions v JOIN memory_facts f ON f.id = v.fact_id "
                    "WHERE f.project_id = :p AND f.user_id LIKE :like"
                ),
                sandbox,
            ).all()
            for vid, rowid in version_rows:
                c.execute(text("DELETE FROM memory_vectors WHERE version_rowid = :r"), {"r": rowid})
                c.execute(text("DELETE FROM memory_fts WHERE version_id = :v"), {"v": vid})
            counts["memory_versions"] = len(version_rows)
            c.execute(
                text(
                    "DELETE FROM memory_fact_versions WHERE fact_id IN "
                    "(SELECT id FROM memory_facts WHERE project_id = :p AND user_id LIKE :like)"
                ),
                sandbox,
            )
            counts["memory_facts"] = c.execute(
                text("DELETE FROM memory_facts WHERE project_id = :p AND user_id LIKE :like"), sandbox
            ).rowcount
            counts["memory_activities"] = c.execute(
                text(
                    "DELETE FROM memory_activities WHERE project_id = :p "
                    "AND (user_id LIKE :like OR run_id IN (SELECT id FROM runs WHERE project_id = :p))"
                ),
                sandbox,
            ).rowcount
            c.execute(
                text(
                    "DELETE FROM event_dependencies WHERE event_id IN "
                    "(SELECT e.event_id FROM events e JOIN runs r ON r.id = e.run_id WHERE r.project_id = :p)"
                ),
                sandbox,
            )
            counts["events"] = c.execute(
                text("DELETE FROM events WHERE run_id IN (SELECT id FROM runs WHERE project_id = :p)"), sandbox
            ).rowcount
            run_ids = [r[0] for r in c.execute(text("SELECT id FROM runs WHERE project_id = :p"), sandbox).all()]
            counts["savings"] = c.execute(text("DELETE FROM savings WHERE project_id = :p"), sandbox).rowcount
            counts["runs"] = c.execute(text("DELETE FROM runs WHERE project_id = :p"), sandbox).rowcount
    finally:
        engine.dispose()
    counts["checkpoints"] = _delete_checkpoints(settings, run_ids)
    return counts


def _delete_checkpoints(settings: Settings, run_ids: list[str]) -> int:
    """Drop the LangGraph checkpoints (thread_id = run id) of deleted runs."""
    path = settings.checkpoint_path
    if not path.exists() or not run_ids:
        return 0
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = sqlite3.connect(path)
    try:
        saver = SqliteSaver(conn)
        for run_id in run_ids:
            saver.delete_thread(run_id)
    finally:
        conn.close()
    return len(run_ids)
