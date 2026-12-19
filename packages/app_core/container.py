"""`build_container(settings)`: the ONE composition root (API, MCP server, CLI and tests)."""

from __future__ import annotations

import contextvars
import logging
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from sqlalchemy import Engine, text

import observability
from agent_runtime import (
    OpenAICompatibleChatModel,
    RuntimeDeps,
    load_dataset,
    resume_check,
    resume_workflow,
    run_workflow,
)
from agent_runtime.resilience import FallbackChatModel, ModelPreflight, RunLimits
from analytics import run_analytics
from app_core.evaluation_service import EvaluationService
from app_core.models import Health
from app_core.services import MemoryQueryService, QueryService, RunService
from app_core.version import VERSION
from causal_analysis import analyze_run, build_graph
from event_store import (
    SqlEventRepository,
    SqlPricingRepository,
    SqlRunRepository,
    SqlSavingsRepository,
    create_engine_for,
    current_revision,
    migrate,
)
from memory import make_memory_service
from memory.scope import validate_scope
from replay import build_replay
from shared.errors import OrphanedRun
from shared.models import EventType, Run, RunStatus, Scope
from shared.ports import ChatModel, EmbeddingProvider, MemoryService
from shared.settings import Settings

log = logging.getLogger(__name__)


@dataclass
class Container:
    settings: Settings
    engine: Engine
    runs: SqlRunRepository
    events: SqlEventRepository
    pricing: SqlPricingRepository
    recorder: observability.RepositoryRecorder
    chat: ChatModel
    memory: MemoryService
    run_service: RunService
    query_service: QueryService
    memory_query_service: MemoryQueryService
    evaluation_service: EvaluationService
    checkpointer: Any = None
    _checkpoint_conn: sqlite3.Connection | None = field(default=None, repr=False)
    _closed: bool = field(default=False, repr=False)

    def health(self) -> Health:
        try:
            with self.engine.connect() as c:
                c.execute(text("SELECT 1"))
            database = f"ok (schema {current_revision(self.engine)})"
            status = "ok"
        except Exception as exc:  # reported, not swallowed: health must answer even when the DB is broken
            database, status = f"error: {type(exc).__name__}", "degraded"
        return Health(
            status=status,
            database=database,
            memory_backend=self.settings.MEMORY_BACKEND,
            memory_fallback=self.memory.is_fallback,
            llm_configured=self.settings.llm_configured,
            version=VERSION,
        )

    def close(self) -> None:
        if not self._closed:
            self.run_service.shutdown(wait=True)
            self.engine.dispose()
            if self._checkpoint_conn is not None:
                self._checkpoint_conn.close()
            self._closed = True


def _chat_from_settings(settings: Settings) -> ChatModel:
    primary = OpenAICompatibleChatModel.from_settings(settings)
    if not settings.FALLBACK_CHAT_MODEL or settings.FALLBACK_CHAT_MODEL == settings.CHAT_MODEL:
        return primary
    fallback = OpenAICompatibleChatModel(
        settings.FALLBACK_CHAT_MODEL,
        base_url=settings.LLM_BASE_URL,
        api_key=settings.api_key,
        timeout_s=settings.LLM_TIMEOUT_SECONDS,
    )
    return FallbackChatModel(primary, fallback)


def _abandon_orphan(
    run: Run, runs: SqlRunRepository, events: SqlEventRepository, recorder: observability.RepositoryRecorder
) -> None:
    """Record that the process running `run` stopped: an `orphaned` error + run_completed (failed)."""
    started = next((e for e in events.list(run.run_id) if e.event_type is EventType.RUN_STARTED), None)

    def record() -> None:
        if started is not None:
            ctx = observability.resume_run(
                run.run_id, run.project_id, run_event_id=started.event_id, trace_id=started.trace_id, recorder=recorder
            )
            observability.record_error(
                ctx, OrphanedRun("the process running this run stopped before it finished; resume it to continue")
            )
            observability.finish_run(ctx, RunStatus.FAILED, None)
        runs.finish(run.run_id, RunStatus.FAILED)

    contextvars.copy_context().run(record)  # keep the recovery's trace context out of this thread


def build_container(
    settings: Settings,
    *,
    chat: ChatModel | None = None,
    embedder: EmbeddingProvider | None = None,
    migrate_db: bool = True,
    recover_orphans: bool = True,
) -> Container:
    """Wire everything. `chat`/`embedder` default to the OpenAI-compatible adapters; tests pass fakes."""
    engine = create_engine_for(settings)
    if migrate_db:
        migrate(engine, settings.EMBEDDING_DIMENSIONS)
    runs, events, pricing = SqlRunRepository(engine), SqlEventRepository(engine), SqlPricingRepository(engine)
    recorder = observability.RepositoryRecorder(events, settings.MAX_PAYLOAD_CHARS)
    observability.set_recorder(recorder)  # the SDK's default recorder in this process
    chat_model = chat or _chat_from_settings(settings)
    preflight = None
    if chat is None and settings.PREFLIGHT_CHECK:
        preflight = ModelPreflight(
            settings.LLM_BASE_URL,
            settings.api_key,
            settings.CHAT_MODEL,
            settings.EMBEDDING_MODEL,
            fallback_model=settings.FALLBACK_CHAT_MODEL,
        )
    memory = make_memory_service(settings, engine, recorder, embedder)
    settings.ensure_home()
    checkpoint_conn = sqlite3.connect(settings.checkpoint_path, check_same_thread=False)
    checkpoint_conn.execute("PRAGMA journal_mode=WAL")
    settings.checkpoint_path.chmod(0o600)
    checkpointer = SqliteSaver(checkpoint_conn)
    runtime = RuntimeDeps(
        runs=runs,
        chat=chat_model,
        memory=memory,
        recorder=recorder,
        checkpointer=checkpointer,
        max_attempts=settings.AGENT_MAX_ATTEMPTS,
        max_concurrency=settings.AGENT_MAX_CONCURRENCY,
        limits=RunLimits(
            deadline_s=settings.RUN_DEADLINE_SECONDS,
            max_llm_calls=settings.RUN_MAX_LLM_CALLS,
            max_tokens=settings.RUN_MAX_TOKENS,
        ),
        preflight=preflight,
        guardrails=settings.GUARDRAILS_ENABLED,
    )

    def execute(run_id: object) -> None:
        run_workflow(run_id, runtime)  # type: ignore[arg-type]

    def resume(run_id: object, decision: dict[str, Any] | None) -> None:
        resume_workflow(run_id, runtime, decision=decision)  # type: ignore[arg-type]

    def check(run_id: object) -> tuple[str, list[str]]:
        return resume_check(run_id, runtime)  # type: ignore[arg-type]

    def abandon(run: Run) -> None:
        _abandon_orphan(run, runs, events, recorder)

    savings = SqlSavingsRepository(engine)
    query_service = QueryService(
        runs,
        events,
        pricing.get,
        build_graph=build_graph,
        build_replay=build_replay,
        run_analytics=run_analytics,
        default_project=settings.DEFAULT_PROJECT_ID,
        savings=savings,
    )
    run_service = RunService(
        runs,
        events,
        execute,
        analyze_run,
        default_project=settings.DEFAULT_PROJECT_ID,
        default_task=load_dataset().default_task,
        resume=resume,
        resume_check=check,
        abandon=abandon,
        on_resume=lambda run_id: query_service.record_saving(run_id, "resume"),
    )
    if recover_orphans:
        recovered = run_service.recover_orphans()
        if recovered:
            log.warning("marked %d orphaned run(s) as failed (resumable): %s", len(recovered), recovered)

    def check_scope(scope: Scope) -> Scope:
        return validate_scope(scope)

    return Container(
        settings=settings,
        engine=engine,
        runs=runs,
        events=events,
        pricing=pricing,
        recorder=recorder,
        chat=chat_model,
        memory=memory,
        run_service=run_service,
        query_service=query_service,
        memory_query_service=MemoryQueryService(memory, check_scope),
        evaluation_service=EvaluationService(runs, events, run_service, load_dataset, settings),
        checkpointer=checkpointer,
        _checkpoint_conn=checkpoint_conn,
    )
