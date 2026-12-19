"""`memoryleak` CLI: thin Typer commands over app_core."""

from __future__ import annotations

import logging
import sys
from typing import Annotated
from uuid import UUID

import typer

from app_core import Container, RunScore, Thresholds, build_container, doctor, initialize, read_token
from shared import MemoryLeakError, Settings
from shared.models import FaultSpec

app = typer.Typer(
    name="memoryleak",
    help="MEMORY LEAK: the black box for AI agents. Local only; one SQLite file.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def _utf8_output() -> None:
    """Explanations contain arrows (→); redirected output on Windows defaults to cp1252."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None and (getattr(stream, "encoding", "") or "").lower() not in ("utf-8", "utf8"):
            reconfigure(encoding="utf-8", errors="replace")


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
    require_approval: Annotated[
        bool, typer.Option(help="Pause before the validator until `memoryleak approve` decides.")
    ] = False,
) -> None:
    """Run the demo workflow (a sandbox run when --fault is given)."""
    faults = [parse_fault(f) for f in fault or []]
    container = _container()
    try:
        run_id = container.run_service.start(task, faults, require_approval=require_approval)
        typer.echo(f"run {run_id} started{' (sandbox)' if faults else ''}")
        if wait:
            container.run_service.wait(run_id, timeout=600)
            _report_outcome(container, run_id)
    except MemoryLeakError as exc:
        raise _fail(exc) from exc
    finally:
        container.close()


def _report_outcome(container: Container, run_id: UUID) -> None:
    run = container.query_service.get_run(run_id)
    if run.awaiting_approval:
        typer.echo(f"run {run_id} is waiting for approval.")
        typer.echo(f"  approve: memoryleak approve {run_id}")
        typer.echo(f'  reject:  memoryleak approve {run_id} --reject --note "why"')
        return
    typer.echo(container.query_service.explain_failure(run_id).text)


@app.command()
def approve(
    run_id: Annotated[str, typer.Argument(help="A run waiting for approval")],
    reject: Annotated[bool, typer.Option("--reject", help="Reject instead of approve.")] = False,
    note: Annotated[str | None, typer.Option(help="Why (recorded on the run).")] = None,
) -> None:
    """Decide on a run paused for approval: approve (continue to the validator) or --reject (fail it)."""
    container = _container()
    try:
        rid = UUID(run_id)
        resumed = container.run_service.approve(rid, "reject" if reject else "approve", note)
        typer.echo(f"run {rid} {'rejected' if reject else 'approved'}; continuing: {', '.join(resumed.next_steps)}")
        container.run_service.wait(rid, timeout=600)
        _report_outcome(container, rid)
    except (MemoryLeakError, ValueError) as exc:
        raise _fail(exc) from exc
    finally:
        container.close()


@app.command()
def cancel(run_id: Annotated[str, typer.Argument(help="A running or paused run")]) -> None:
    """Stop a run at its next step or model call (recorded as failed, flag `cancelled`)."""
    container = _container()
    try:
        rid = UUID(run_id)
        accepted = container.run_service.cancel(rid)
        note = " (it was waiting for approval)" if accepted.was_awaiting_approval else ""
        typer.echo(f"run {rid}: cancel requested{note}")
        container.run_service.wait(rid, timeout=600)
    except (MemoryLeakError, ValueError) as exc:
        raise _fail(exc) from exc
    finally:
        container.close()


@app.command()
def resume(run_id: Annotated[str, typer.Argument(help="A run that crashed partway, or 'latest'")]) -> None:
    """Resume a crashed run from its last checkpoint (completed steps are not repeated)."""
    container = _container()
    try:
        q = container.query_service
        rid = q.latest_run_id(failed_only=True) if run_id == "latest" else UUID(run_id)
        resumed = container.run_service.resume(rid)
        typer.echo(f"run {rid} resuming at: {', '.join(resumed.next_steps)}")
        container.run_service.wait(rid, timeout=600)
        _report_outcome(container, rid)
    except (MemoryLeakError, ValueError) as exc:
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


def _pct(v: float | None) -> str:
    return "  n/a" if v is None else f"{v:5.0%}"


def _score_line(s: RunScore) -> str:
    kind = ",".join(s.fault_kinds) or "healthy"
    if s.fault_kinds:
        detail = f"detected={s.fault_detected} root_cause={s.root_cause_correct} ({s.root_cause_confidence})"
    else:
        detail = (
            f"acc={_pct(s.claim_accuracy)} ground={_pct(s.grounding_rate)} cover={_pct(s.coverage)} "
            f"decision={s.decision_correct}"
        )
    secs = "n/a" if s.duration_ms is None else f"{s.duration_ms / 1000:.1f}s"
    retried = {k: v for k, v in s.step_attempts.items() if v > 1}
    if retried:
        detail += " retried=" + ",".join(f"{k}x{v}" for k, v in retried.items())
    verdict = "PASS" if s.passed else "FAIL"
    return f"{verdict} {s.quality_score:6.1f}  {kind:<20} {detail}  trace={_pct(s.trace_integrity)} {secs}"


@app.command()
def score(run_id: Annotated[str, typer.Argument(help="Run id, or 'latest'")] = "latest") -> None:
    """Score one run: accuracy, grounding, coverage, decision, trace integrity, fault handling."""
    container = _container()
    try:
        rid = container.query_service.latest_run_id() if run_id == "latest" else UUID(run_id)
        s = container.evaluation_service.score(rid)
        typer.echo(_score_line(s))
        for issue in s.issues:
            typer.echo(f"  - {issue}")
    except (MemoryLeakError, ValueError) as exc:
        raise _fail(exc) from exc
    finally:
        container.close()


@app.command("eval")
def evaluate(
    healthy: Annotated[int, typer.Option(min=0, max=50, help="Normal runs to score.")] = 5,
    fault_repeats: Annotated[int, typer.Option(min=0, max=20, help="Runs per fault kind (all six kinds).")] = 1,
    min_quality: Annotated[float, typer.Option(min=0, max=100, help="Pass threshold for mean quality score.")] = 90.0,
    json_out: Annotated[str | None, typer.Option("--json", help="Also write the report to this file.")] = None,
) -> None:
    """Benchmark the agents end to end and fail (exit 1) if any threshold is missed."""
    from pathlib import Path

    container = _container()
    try:
        s = container.settings
        typer.echo(f"Evaluating {healthy} healthy run(s) + {fault_repeats}x5 fault runs on {s.CHAT_MODEL} ...")
        report = container.evaluation_service.benchmark(
            healthy_runs=healthy,
            fault_repeats=fault_repeats,
            thresholds=Thresholds(min_quality_score=min_quality),
            on_run=lambda r: typer.echo(_score_line(r)),
        )
    except MemoryLeakError as exc:
        raise _fail(exc) from exc
    finally:
        container.close()
    m = report.summary

    def num(v: float | None, fmt: str) -> str:
        return "n/a" if v is None else format(v, fmt)

    typer.echo("")
    typer.echo(
        f"healthy pass rate   {num(m.healthy_pass_rate, '.0%')}   mean quality {num(m.mean_quality_score, '.1f')}"
    )
    typer.echo(
        f"claim accuracy      {num(m.mean_claim_accuracy, '.0%')}   grounding {num(m.mean_grounding_rate, '.0%')}   "
        f"decision accuracy {num(m.decision_accuracy, '.0%')}"
    )
    typer.echo(
        f"fault detection     {num(m.detection_rate, '.0%')}   root-cause accuracy {num(m.root_cause_accuracy, '.0%')}"
    )
    typer.echo(
        f"trace integrity     {num(m.mean_trace_integrity, '.0%')}   latency p50/p95 {m.latency_p50_ms}/"
        f"{m.latency_p95_ms} ms   tokens/run {num(m.mean_tokens_per_run, '.0f')}   retries {m.total_retries}"
    )
    typer.echo(
        f"step gates          first-pass {num(m.first_pass_rate, '.0%')}   "
        f"mean attempts/step {num(m.mean_step_attempts, '.2f')}"
    )
    if json_out:
        Path(json_out).write_text(report.model_dump_json(indent=2), encoding="utf-8")
    if m.passed:
        typer.secho("EVAL PASSED", fg="green")
    else:
        typer.secho("EVAL FAILED: " + "; ".join(m.failures), fg="red")
        raise typer.Exit(1)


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
