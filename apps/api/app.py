"""FastAPI app factory. Every route is thin: parse → call app_core in a thread → return the model."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar
from uuid import UUID

from fastapi import FastAPI, Query, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.websockets import WebSocketDisconnect, WebSocketState

from api.schemas import (
    ApproveRequest,
    ErrorResponse,
    FlagRequest,
    InjectFailureRequest,
    MemorySearchRequest,
    StartRunRequest,
)
from api.security import ApiGuard, HostGuard
from app_core import (
    Container,
    EvalReport,
    Explanation,
    Health,
    RunCancelAccepted,
    RunCreated,
    RunDetail,
    RunResumed,
    RunScore,
    RunSummary,
    read_token,
    token_matches,
)
from app_core.connect import ConnectInfo, connect_info
from app_core.overview import Overview
from app_core.setup import WEB_DIST
from app_core.version import VERSION
from shared.errors import (
    MemoryLeakError,
    NotFound,
    ProviderError,
    ScopeViolation,
    Unauthorized,
    ValidationFailed,
)
from shared.models import (
    Event,
    EventDetail,
    FactSummary,
    FactVersion,
    FailureImpact,
    MemoryActivity,
    ReplayTimeline,
    RunAnalytics,
    RunGraph,
    RunLineage,
    RunStatus,
    Scope,
    SearchResult,
)

log = logging.getLogger(__name__)
T = TypeVar("T")

STATUS_FOR: list[tuple[type[BaseException], int]] = [
    (NotFound, 404),
    (Unauthorized, 401),
    (ScopeViolation, 403),
    (ValidationFailed, 422),
    (ProviderError, 502),
]
POLL_SECONDS = 0.3
ANALYSIS_GRACE_SECONDS = 15.0
ERRORS: dict[int | str, dict[str, Any]] = {s: {"model": ErrorResponse} for s in (401, 404, 413, 422, 501)}


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _not_built_page() -> str:
    return (
        "<!doctype html><meta charset=utf-8><title>MEMORY LEAK</title>"
        "<body style='font-family:system-ui;max-width:40rem;margin:4rem auto'>"
        "<h1>MEMORY LEAK API is running</h1><p>The dashboard has not been built yet. Run "
        "<code>cd apps/web &amp;&amp; npm ci &amp;&amp; npm run build</code>, then restart "
        "<code>memoryleak serve</code>.</p><p>API reference: <a href='/api/docs'>/api/docs</a></p>"
    )


def create_app(container: Container, *, token: str | None = None, web_dist: Path = WEB_DIST) -> FastAPI:
    expected = token or read_token(container.settings)
    if not expected:
        raise Unauthorized("no local token: run `memoryleak init` first")
    settings = container.settings
    runs, queries, memory = container.run_service, container.query_service, container.memory_query_service

    app = FastAPI(
        title="MEMORY LEAK",
        version=container.health().version,
        description="Local API for recorded multi-agent runs. Every /api route except /api/health needs "
        "`Authorization: Bearer <token>` (see `memoryleak serve`).",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    async def call(fn: Callable[..., T], *args: Any) -> T:
        return await run_in_threadpool(fn, *args)

    # ---------------------------------------------------------------- errors

    @app.exception_handler(MemoryLeakError)
    async def _domain_error(_: Request, exc: MemoryLeakError) -> JSONResponse:
        status = next((s for cls, s in STATUS_FOR if isinstance(exc, cls)), 500)
        if status == 500:
            log.exception("unmapped domain error", exc_info=exc)
        return error_response(status, exc.code, str(exc))

    @app.exception_handler(NotImplementedError)
    async def _not_implemented(_: Request, exc: NotImplementedError) -> JSONResponse:
        return error_response(501, "not_implemented", str(exc) or "not implemented")

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        return error_response(422, "validation_failed", f"{where}: {first.get('msg', 'invalid request')}")

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return error_response(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", exc_info=exc)
        return error_response(500, "internal_error", "internal error (see server log)")

    # ---------------------------------------------------------------- routes

    @app.get("/api/health", response_model=Health, tags=["system"])
    async def health() -> Health:
        return await call(container.health)

    @app.post("/api/runs", response_model=RunCreated, status_code=202, responses=ERRORS, tags=["runs"])
    async def start_run(body: StartRunRequest) -> RunCreated:
        return RunCreated(
            run_id=await call(lambda: runs.start(body.task, body.faults, require_approval=body.require_approval))
        )

    @app.get("/api/runs", response_model=list[RunSummary], responses=ERRORS, tags=["runs"])
    async def list_runs(
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0, le=10_000),
        q: str | None = Query(None, max_length=200, description="task text or run id prefix"),
        status: RunStatus | None = None,
    ) -> list[RunSummary]:
        return await call(lambda: queries.list_runs(limit, q=q, status=status, offset=offset))

    # ------------------------------------------------- ADR 0006: dashboard reads

    @app.get("/api/overview", response_model=Overview, responses=ERRORS, tags=["dashboard"])
    async def overview(days: int = Query(7, description="7, 30 or 90")) -> Overview:
        return await call(queries.overview, days)

    @app.get("/api/connect", response_model=ConnectInfo, tags=["dashboard"])
    async def connect() -> ConnectInfo:
        return connect_info(container.settings, VERSION)

    @app.get("/api/runs/{run_id}/impact", response_model=FailureImpact, responses=ERRORS, tags=["analysis"])
    async def get_impact(run_id: UUID) -> FailureImpact:
        return await call(queries.get_impact, run_id)

    @app.get("/api/runs/{run_id}/lineage", response_model=RunLineage, responses=ERRORS, tags=["analysis"])
    async def get_lineage(run_id: UUID) -> RunLineage:
        return await call(queries.get_lineage, run_id)

    @app.get("/api/runs/{run_id}/memory", response_model=list[MemoryActivity], responses=ERRORS, tags=["memory"])
    async def run_memory(run_id: UUID) -> list[MemoryActivity]:
        await call(queries.run_record, run_id)
        return await call(container.memory_query_service.run_activity, run_id)

    @app.get("/api/runs/{run_id}/export", responses=ERRORS, tags=["runs"])
    async def export_run(run_id: UUID) -> JSONResponse:
        bundle = await call(queries.export_run, run_id)
        return JSONResponse(
            bundle, headers={"Content-Disposition": f'attachment; filename="memoryleak-run-{run_id}.json"'}
        )

    @app.get("/api/events/{event_id}", response_model=Event, responses=ERRORS, tags=["runs"])
    async def get_event(event_id: UUID) -> Event:
        return await call(queries.get_event, event_id)

    @app.get("/api/events/{event_id}/detail", response_model=EventDetail, responses=ERRORS, tags=["analysis"])
    async def get_event_detail(event_id: UUID) -> EventDetail:
        return await call(queries.get_event_detail, event_id)

    @app.get("/api/memory/facts", response_model=list[FactSummary], responses=ERRORS, tags=["memory"])
    async def list_facts(
        project_id: str = Query(..., max_length=128),
        user_id: str | None = Query(None, max_length=128),
        q: str | None = Query(None, max_length=200, description="part of the fact key"),
        limit: int = Query(100, ge=1, le=500),
    ) -> list[FactSummary]:
        return await call(
            container.memory_query_service.list_facts, Scope(project_id=project_id, user_id=user_id), q, limit
        )

    @app.get("/api/runs/{run_id}", response_model=RunDetail, responses=ERRORS, tags=["runs"])
    async def get_run(run_id: UUID) -> RunDetail:
        return await call(queries.get_run, run_id)

    @app.get("/api/runs/{run_id}/events", response_model=list[Event], responses=ERRORS, tags=["runs"])
    async def list_events(run_id: UUID, after_sequence: int | None = Query(None, ge=0)) -> list[Event]:
        return await call(queries.list_events, run_id, after_sequence)

    @app.get("/api/runs/{run_id}/graph", response_model=RunGraph, responses=ERRORS, tags=["analysis"])
    async def get_graph(run_id: UUID) -> RunGraph:
        return await call(queries.get_graph, run_id)

    @app.get("/api/runs/{run_id}/replay", response_model=ReplayTimeline, responses=ERRORS, tags=["analysis"])
    async def get_replay(run_id: UUID) -> ReplayTimeline:
        return await call(queries.get_replay, run_id)

    @app.get("/api/runs/{run_id}/analytics", response_model=RunAnalytics, responses=ERRORS, tags=["analysis"])
    async def get_analytics(run_id: UUID) -> RunAnalytics:
        return await call(queries.get_analytics, run_id)

    @app.get("/api/runs/{run_id}/explain", response_model=Explanation, responses=ERRORS, tags=["analysis"])
    async def explain(run_id: UUID) -> Explanation:
        return await call(queries.explain_failure, run_id)

    @app.get("/api/runs/{run_id}/score", response_model=RunScore, responses=ERRORS, tags=["evaluation"])
    async def score(run_id: UUID) -> RunScore:
        return await call(container.evaluation_service.score, run_id)

    @app.get("/api/evals/latest", response_model=EvalReport, responses=ERRORS, tags=["evaluation"])
    async def latest_eval() -> EvalReport:
        return await call(container.evaluation_service.latest_report)

    @app.post(
        "/api/runs/{run_id}/inject-failure",
        response_model=RunCreated,
        status_code=202,
        responses=ERRORS,
        tags=["runs"],
    )
    async def inject_failure(run_id: UUID, body: InjectFailureRequest) -> RunCreated:
        return RunCreated(run_id=await call(runs.inject_failure, run_id, body.faults))

    @app.post("/api/runs/{run_id}/approve", response_model=RunResumed, status_code=202, responses=ERRORS, tags=["runs"])
    async def approve(run_id: UUID, body: ApproveRequest) -> RunResumed:
        return await call(runs.approve, run_id, body.decision, body.note)

    @app.post(
        "/api/runs/{run_id}/cancel",
        response_model=RunCancelAccepted,
        status_code=202,
        responses=ERRORS,
        tags=["runs"],
    )
    async def cancel(run_id: UUID) -> RunCancelAccepted:
        return await call(runs.cancel, run_id)

    @app.post("/api/runs/{run_id}/resume", response_model=RunResumed, status_code=202, responses=ERRORS, tags=["runs"])
    async def resume(run_id: UUID) -> RunResumed:
        return await call(runs.resume, run_id)

    @app.post("/api/events/{event_id}/flag", response_model=Event, responses=ERRORS, tags=["runs"])
    async def flag_event(event_id: UUID, body: FlagRequest) -> Event:
        return await call(runs.flag_event, event_id, body.reason)

    @app.post("/api/memory/search", response_model=list[SearchResult], responses=ERRORS, tags=["memory"])
    async def search_memory(body: MemorySearchRequest) -> list[SearchResult]:
        return await call(
            lambda: memory.search(
                body.scope,
                body.query,
                body.limit,
                filter=body.filter,
                threshold=body.threshold,
                include_forgotten=body.include_forgotten,
            )
        )

    @app.get("/api/memory/facts/{fact_id}/history", response_model=list[FactVersion], responses=ERRORS, tags=["memory"])
    async def fact_history(
        fact_id: UUID, project_id: str = Query(..., max_length=128), user_id: str | None = Query(None, max_length=128)
    ) -> list[FactVersion]:
        return await call(memory.history, Scope(project_id=project_id, user_id=user_id), fact_id)

    # ------------------------------------------------------------- websocket

    @app.websocket("/ws/runs/{run_id}")
    async def run_stream(websocket: WebSocket, run_id: str, token: str | None = None, after_sequence: int = 0) -> None:
        if not token_matches(expected, token):
            await websocket.close(code=4401, reason="missing or invalid local token")
            return
        try:
            rid = UUID(run_id)
            run = await call(queries.run_record, rid)
        except (ValueError, NotFound):
            await websocket.close(code=4404, reason="run not found")
            return
        await websocket.accept()
        last, sent_status = max(after_sequence, 0), None
        finished_at: float | None = None
        loop = asyncio.get_running_loop()
        try:
            while True:
                for event in await call(queries.list_events, rid, last):
                    await websocket.send_json({"type": "event_created", "event": event.model_dump(mode="json")})
                    last = event.sequence or last
                run = await call(queries.run_record, rid)
                if run.status is not sent_status:
                    await websocket.send_json({"type": "run_status", "run_id": str(rid), "status": run.status.value})
                    sent_status = run.status
                if run.status is not RunStatus.RUNNING:
                    if run.root_cause is not None:
                        for event in await call(queries.list_events, rid, last):
                            await websocket.send_json({"type": "event_created", "event": event.model_dump(mode="json")})
                        await websocket.send_json({"type": "analysis_ready", "run_id": str(rid)})
                        break
                    finished_at = finished_at or loop.time()
                    if loop.time() - finished_at > ANALYSIS_GRACE_SECONDS:
                        break  # analysis never arrived (it is logged server-side); stop tailing
                try:
                    message = await asyncio.wait_for(websocket.receive(), timeout=POLL_SECONDS)
                    if message["type"] == "websocket.disconnect":
                        return
                except TimeoutError:
                    pass
        except WebSocketDisconnect:
            return
        if websocket.client_state is WebSocketState.CONNECTED:
            await websocket.close(code=1000)

    # ------------------------------------------------------------- dashboard

    dist = web_dist.resolve()
    index = dist / "index.html"

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    async def dashboard(path: str) -> Response:
        if path.startswith(("api/", "ws/")) or path in ("api", "ws"):
            return error_response(404, "not_found", "Not Found")
        if not index.exists():
            return HTMLResponse(_not_built_page())
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(dist):
            return FileResponse(candidate)
        return FileResponse(index)

    # ------------------------------------------------------------ middleware
    # Added inner → outer: ApiGuard (token, body limit, headers), CORS, HostGuard (outermost).
    app.add_middleware(ApiGuard, token=expected)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[f"http://127.0.0.1:{settings.API_PORT}", f"http://localhost:{settings.API_PORT}"],
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )
    app.add_middleware(HostGuard)
    return app
