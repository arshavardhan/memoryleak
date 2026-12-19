"""`memoryleak` CLI: thin Typer commands over app_core."""

from __future__ import annotations

import logging
import sys
from typing import Annotated
from uuid import UUID

import typer

from app_core import Container, build_container, doctor, initialize, read_token
from shared import MemoryLeakError, Settings
from shared.models import FaultSpec

app = typer.Typer(
    name="memoryleak",
    help="MEMORY LEAK: the black box for AI agents. Local only; one SQLite file.",
    no_args_is_help=True,
    add_completion=False,
)


def _settings() -> Settings:
    try:
        return Settings()
    except Exception as exc:  # invalid configuration is a user error: say what to fix
        typer.secho(f"Invalid settings: {exc}", fg="red", err=True)
        raise typer.Exit(2) from exc


def _container() -> Container:
    return build_container(_settings())


def _fail(exc: Exception) -> typer.Exit:
    typer.secho(f"error: {exc}", fg="red", err=True)
    return typer.Exit(1)


def parse_fault(value: str) -> FaultSpec:
    """`kind:agent` → FaultSpec, e.g. `memory_poison:research`."""
    kind, sep, agent = value.partition(":")
    if not sep:
        raise typer.BadParameter("use kind:agent, e.g. memory_poison:research")
    try:
        return FaultSpec.model_validate({"kind": kind, "target_agent": agent})
    except Exception as exc:
        raise typer.BadParameter(f"unknown fault {value!r}: {exc}") from exc


@app.command()
def init(rotate_token: Annotated[bool, typer.Option(help="Replace the existing local token.")] = False) -> None:
    """Create the home folder, local token and database; run migrations; seed filled-in prices."""
    report = initialize(_settings(), rotate_token=rotate_token)
    typer.echo(f"home      {report.home} (700)")
    typer.echo(f"database  {report.database} (schema {report.schema_revision})")
    typer.echo(f"token     {'created' if report.token_created else 'kept'} (mode 600)")
    typer.echo(f"pricing   {report.pricing_seeded} model(s) from pricing.yaml")
    typer.secho("Ready. Next: memoryleak serve", fg="green")


@app.command()
def serve() -> None:
    """Run the API, WebSocket and dashboard on 127.0.0.1 and print the tokenized URL."""
    import uvicorn

    from api import create_app

    settings = _settings()
    token = read_token(settings)
    if not token:
        raise _fail(RuntimeError("no local token; run `memoryleak init` first"))
    container = build_container(settings)
    try:
        url = f"http://{settings.API_HOST}:{settings.API_PORT}/#token={token}"
        typer.secho(f"MEMORY LEAK dashboard: {url}", fg="green")
        typer.echo("(the token is in the URL fragment; keep this link to yourself)")
        uvicorn.run(
            create_app(container, token=token), host=settings.API_HOST, port=settings.API_PORT, log_level="info"
        )
    finally:
        container.close()


@app.command()
def mcp() -> None:
    """Run the MCP server over stdio (started by Claude Code, Cursor or Codex)."""
    from mcp_server import build_server

    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)  # stdout carries the protocol
    container = _container()
    try:
        build_server(container).run("stdio")
    finally:
        container.close()


@app.command("run-demo")
def run_demo(
    fault: Annotated[list[str] | None, typer.Option("--fault", help="kind:agent, repeatable")] = None,
    task: Annotated[str | None, typer.Option(help="Override the demo task.")] = None,
    wait: Annotated[bool, typer.Option(help="Wait for the run and print the explanation.")] = True,
) -> None:
    """Run the four-agent demo (a sandbox run when --fault is given)."""
    faults = [parse_fault(f) for f in fault or []]
    container = _container()
    try:
        run_id = container.run_service.start(task, faults)
        typer.echo(f"run {run_id} started{' (sandbox)' if faults else ''}")
        if wait:
            container.run_service.wait(run_id, timeout=600)
            typer.echo(container.query_service.explain_failure(run_id).text)
    except MemoryLeakError as exc:
        raise _fail(exc) from exc
    finally:
        container.close()


@app.command()
def explain(run_id: Annotated[str, typer.Argument(help="Run id, or 'latest'")]) -> None:
    """Explain a run's failure: root cause, impact path and evidence (no LLM)."""
    container = _container()
    try:
        q = container.query_service
        rid = q.latest_run_id() if run_id == "latest" else UUID(run_id)
        typer.echo(q.explain_failure(rid).text)
    except (MemoryLeakError, ValueError) as exc:
        raise _fail(exc) from exc
    finally:
        container.close()


@app.command("doctor")
def doctor_cmd() -> None:
    """Check Python, database, sqlite-vec, FTS5, LLM settings and the built dashboard."""
    checks = doctor(_settings())
    for c in checks:
        typer.secho(f"{'ok ' if c.ok else 'FIX'} {c.name:<11} {c.detail}", fg="green" if c.ok else "yellow")
        if not c.ok and c.fix:
            typer.echo(f"    → {c.fix}")
    if not all(c.ok for c in checks):
        raise typer.Exit(1)


if __name__ == "__main__":  # pragma: no cover
    app()
