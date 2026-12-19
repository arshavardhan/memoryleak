# MEMORY LEAK shared contract

The team has three builders, one per section: **backend**, **AI agents** and **frontend**. All three prompts end with this same section. It is the agreement between them. If something here must change, stop and tell the human driving this session, so the whole team agrees first. The first builder to start copies this section to `docs/contracts.md`, the HLD and LLD below to `docs/design/hld.md` and `docs/design/lld.md`; from then on those files are the source of truth.

### 1. Product and principles

**MEMORY LEAK is the black box for AI agents.** It records multi-agent LangGraph runs as events, traces how information moves between agents and through memory, finds the earliest evidenced failure and everything it affected, replays past runs from saved data with no new LLM calls, and injects controlled faults into sandbox runs. It ships as a **local plugin**: a Python package with an SDK, a local dashboard, a CLI and an **MCP server**, so developers can ask Claude Code, Cursor or Codex "why did run 42 fail?". It includes our own memory engine. We do NOT use Supermemory or any external memory service.

What makes it different (keep every design decision pointed at these):
1. **Cause, not just traces:** root cause with an evidence trail, labelled confirmed or suspected.
2. **Memory forensics:** every fact's writer, version and readers are traced.
3. **Local-first and inside your tools:** runs on the developer's machine; reachable through MCP.

Principles every builder follows:
- **Craft over coverage.** This is a 24-hour build. Polish the core loop (record → detect → explain → replay → ask through MCP) until it is excellent. Anything not on that loop stays behind an interface with a clear `NotImplementedError("planned: …")` and a line in `docs/roadmap.md`. Never describe planned work as done.
- **Local only.** No cloud deployment, no Docker required, no external services except the LLM provider. One SQLite file holds everything.
- **SOLID.** Single-purpose modules; new fault kinds, storage backends and model providers are added by registering a class, not by editing existing ones (open/closed); every storage and model dependency sits behind a small interface (`Protocol`) in `packages/shared/ports.py`; services receive their dependencies through constructors (dependency inversion), wired in ONE composition root.
- **DRY.** One schema source: Pydantic models → OpenAPI → generated TypeScript types. One application service layer (`app_core`) used by REST, MCP and CLI alike; adapters never hold business logic. One settings object. One redaction function.
- **Honest data.** Unknown values stay `None` and are shown as "Unavailable". Never fabricate tokens, costs, embeddings or results.

### 2. Standard SDLC (how we work)

| Stage | What it means here |
| --- | --- |
| Requirements | This contract and the "Must / Should / Won't" list in section 12 |
| Design | `docs/design/hld.md`, `docs/design/lld.md`, and a short ADR in `docs/adr/NNNN-title.md` for any decision that changes an interface |
| Build | One branch per builder (`backend/…`, `agents/…`, `frontend/…`), small commits in Conventional Commits style (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`) |
| Test | Unit tests per module, integration tests per boundary, one end-to-end demo test. Unit tests never call an LLM: fakes implement the same ports |
| Review | Pull request into `main` with the checklist in section 11; the other two builders skim every PR touching `packages/shared` |
| Release | Tag `v0.1.0` at feature freeze; `CHANGELOG.md`; `README.md` with a 3-command quickstart |

Tooling (backend sets it up; everyone runs it before each commit through `pre-commit`): `ruff` (lint and format), `mypy --strict` on `packages/`, `pytest`, `import-linter` (enforces the dependency rules in the LLD), `eslint`, `prettier`, `tsc --noEmit`, `vitest`. A GitHub Actions workflow runs the same checks on every PR.

### 3. High-level design (HLD)

```text
 Developer's machine (everything below runs locally; nothing listens beyond 127.0.0.1)
 ┌──────────────────────────────────────────────────────────────────────────────────────┐
 │                                                                                      │
 │  Agent app (LangGraph)          AI coding tools                Browser               │
 │  + memoryleak SDK               Claude Code / Cursor / Codex   localhost dashboard   │
 │        │ (in-process)                  │ MCP over stdio              │ REST + WS     │
 │        ▼                               ▼                             ▼               │
 │  ┌───────────────┐            ┌─────────────────┐           ┌──────────────────┐     │
 │  │ Observability │            │   MCP adapter   │           │   API adapter    │     │
 │  │ (SDK: record) │            │ (mcp_server)    │           │ (FastAPI + WS)   │     │
 │  └──────┬────────┘            └────────┬────────┘           └────────┬─────────┘     │
 │         │                              └──────────────┬──────────────┘   CLI adapter │
 │         │                                             ▼                  (memoryleak)│
 │         │                          ┌────────────────────────────────────┐     │      │
 │         │                          │ Application core (app_core)        │◄────┘      │
 │         │                          │ RunService · QueryService ·        │            │
 │         │                          │ MemoryQueryService · Container     │            │
 │         │                          └───────┬───────────────┬────────────┘            │
 │         ▼                                  ▼               ▼                         │
 │  ┌──────────────┐   ┌──────────────────────────┐   ┌──────────────────────────────┐  │
 │  │ Event store  │   │ Agent runtime + Memory   │   │ Analysis (pure functions)    │  │
 │  │ (repos)      │   │ engine + Fault injection │   │ root cause · graph · replay  │  │
 │  └──────┬───────┘   └──────┬────────────┬──────┘   │ · analytics                  │  │
 │         │                  │            │          └──────────────────────────────┘  │
 │         ▼                  ▼            ▼                                            │
 │  ┌──────────────────────────────┐   ┌────────────────────────────────────┐           │
 │  │ SQLite file (~/.memoryleak/) │   │ LLM provider port                  │───────────┼──► OpenAI API, or a local
 │  │ WAL · FTS5 · sqlite-vec      │   │ chat + embeddings (OpenAI-compat.) │           │    Ollama via base URL
 │  └──────────────────────────────┘   └────────────────────────────────────┘           │
 └──────────────────────────────────────────────────────────────────────────────────────┘
```

- **One process per entry point, one shared database file.** `memoryleak serve` runs the API, WebSocket and the built dashboard on `127.0.0.1:8000`. `memoryleak mcp` runs the MCP server over stdio (started by the AI tool). Both open the same SQLite file in WAL mode, so a run started from MCP shows up live in the dashboard.
- **Live updates by tailing the database**, not by in-process callbacks: the WebSocket handler reads new events for its run every 300 ms with `after_sequence`. This works across processes and keeps the recorder simple.
- **LLM provider is swappable:** any OpenAI-compatible endpoint (`LLM_BASE_URL`), so the whole stack can run fully offline with Ollama.

### 4. Low-level design (LLD)

**Layers and dependency rule** (arrows point to what a layer may import; `import-linter` enforces it):

```text
adapters        apps/api   packages/mcp_server   packages/cli   apps/web (HTTP only)
   │
   ▼
application     packages/app_core          (services, composition root)
   │
   ▼
domain logic    agent_runtime  memory  failure_injection  causal_analysis  replay  analytics
   │
   ▼
infrastructure  observability   event_store (SQLite repos, sessions)
   │
   ▼
kernel          shared   (models, enums, ports, settings, errors, redaction)
```

- `shared` imports nothing from the project. Analysis packages (`causal_analysis`, `replay`, `analytics`) import only `shared`: they are **pure functions over data**, which makes them trivially testable.
- Adapters import only `app_core` and `shared`. No adapter touches a repository directly.
- `app_core.container.build_container(settings)` is the ONE composition root. It creates the engine, repositories, providers, recorder, memory service and services, and is used by the API, MCP server, CLI and integration tests alike.

**Ports** (`packages/shared/ports.py`, all `typing.Protocol`, all synchronous):

```python
class RunRepository(Protocol):
    def create(self, project_id: str, task: str, faults: list[FaultSpec], is_sandbox: bool) -> UUID: ...
    def get(self, run_id: UUID) -> Run | None: ...
    def list(self, project_id: str, limit: int = 50) -> list[Run]: ...
    def finish(self, run_id: UUID, status: RunStatus) -> None: ...
    def set_root_cause(self, run_id: UUID, report: RootCauseReport) -> None: ...


class EventRepository(Protocol):
    def append(self, event: Event) -> Event: ...  # assigns sequence, writes dependencies
    def list(self, run_id: UUID, after_sequence: int | None = None) -> list[Event]: ...
    def get(self, event_id: UUID) -> Event | None: ...
    def dependencies(self, run_id: UUID) -> list[Dependency]: ...
    def add_flag(self, event_id: UUID, flag: str, reason: str) -> Event: ...


class PricingRepository(Protocol):
    def get(self, model_name: str) -> Pricing | None: ...


class MemoryRepository(Protocol):  # implemented by memory (SQLite) and memory (in-memory)
    def upsert_version(
        self, scope: Scope, fact_key: str, content: str, embedding: list[float], meta: VersionMeta
    ) -> FactVersion: ...
    def active_version(self, scope: Scope, fact_key: str) -> FactVersion | None: ...
    def vector_search(self, scope: Scope, embedding: list[float], k: int) -> list[tuple[FactVersion, int]]: ...
    def keyword_search(self, scope: Scope, query: str, k: int) -> list[tuple[FactVersion, int]]: ...
    def history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]: ...
    def log_activity(self, activity: MemoryActivity) -> None: ...


class ChatModel(Protocol):
    def complete_json(self, messages: list[dict], schema: type[BaseModel]) -> tuple[BaseModel, Usage | None, str]: ...

    # returns (validated output, usage or None, model name); records an llm_call event via observability


class EmbeddingProvider(Protocol):
    @property
    def model_name(self) -> str: ...
    @property
    def dimensions(self) -> int: ...
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class EventRecorder(Protocol):
    def record(self, event: Event) -> Event: ...
```

**Main sequence (start a sandbox run from the dashboard or MCP):**

```text
Adapter ──► RunService.start(task, faults)
              ├─ RunRepository.create(...)                       → run_id (status running)
              └─ worker thread: agent_runtime.run_workflow(run_id, deps)
                   ├─ observability.start_run(run_id)            → run_started
                   ├─ graph.invoke(state, config=trace_config(ctx))
                   │    each node (traced_node): agent_started → tool/llm/memory spans → state_update → agent_completed
                   │    memory.save_fact / memory.search         → memory_save / memory_search (+ activity rows)
                   │    FaultPlan hooks                           → injected_fault (+ step marked injected)
                   ├─ observability.finish_run(status)           → run_completed
                   └─ RunService: analyze → RunRepository.set_root_cause(report)
Dashboard WS ◄── tails EventRepository.list(run_id, after_sequence) every 300 ms; sends analysis_ready when root_cause is set
```

**Module responsibilities and owners:**

| Module | Responsibility | Owner |
| --- | --- | --- |
| `shared` | Models, enums, ports, `Settings`, errors, `redact()` | Backend |
| `event_store` | SQLite engine (WAL, sqlite-vec loaded), sessions, Alembic migrations, run/event/pricing repositories | Backend |
| `observability` | TraceContext, recorder, `span`, `traced_node`, `traced_tool`, `note_consumed`, `start_run`, `finish_run`, `trace_config` | Backend |
| `memoryleak` | Public SDK facade: re-exports the instrumentation API for users' agent apps | Backend |
| `app_core` | `RunService`, `QueryService`, `MemoryQueryService`, `build_container` | Backend |
| `apps/api` | FastAPI routes, WebSocket, security middleware, serves the built dashboard | Backend |
| `mcp_server` | MCP tools over stdio, calling `app_core` | Backend |
| `cli` | `memoryleak` commands: `init`, `serve`, `mcp`, `run-demo`, `explain`, `doctor` | Backend |
| `agent_runtime` | Four LangGraph agents, demo dataset and tool, OpenAI-compatible `ChatModel` adapter, `run_workflow` | AI agents |
| `memory` | Memory engine: service, SQLite and in-memory repositories, embedding adapter, hybrid ranking | AI agents |
| `failure_injection` | `FaultSpec`, `FaultPlan`, fault handler registry | AI agents |
| `causal_analysis` | `analyze_run`, `build_graph` (pure) | AI agents |
| `replay` | `build_replay` (pure, read-only) | AI agents |
| `analytics` | `run_analytics` (pure) | AI agents |
| `apps/web` | React dashboard | Frontend |

### 5. Repository layout

```text
memory-leak/
  apps/
    api/                    # FastAPI app (backend)
    web/                    # React + TypeScript dashboard (frontend); `npm run build` → apps/web/dist
  packages/
    shared/  event_store/  observability/  memoryleak/  app_core/  mcp_server/  cli/        (backend)
    agent_runtime/  memory/  failure_injection/  causal_analysis/  replay/  analytics/      (AI agents)
  migrations/               # Alembic (backend; AI agents builder reviews memory tables)
  docs/  contracts.md  design/hld.md  design/lld.md  adr/  roadmap.md  api.md  mcp.md
  tests/e2e/                # cross-section tests
  pyproject.toml            # one Python project, console script `memoryleak`
  .env.example  .pre-commit-config.yaml  .importlinter  CHANGELOG.md  README.md
```

Python 3.11+. Every folder under `packages/` is importable by its own name. All Python package code is **synchronous**; only FastAPI routes and the WebSocket handler are async and call package code through `run_in_threadpool`. Agent runs execute in a worker thread.

### 6. Settings (`shared.Settings`, pydantic-settings; `.env.example` holds placeholders only)

`MEMORY_LEAK_HOME` (default `~/.memoryleak`; created with permissions 700) · `DATABASE_PATH` (default `$MEMORY_LEAK_HOME/memoryleak.db`) · `LLM_BASE_URL` (default OpenAI; e.g. `http://localhost:11434/v1` for Ollama) · `LLM_API_KEY` · `CHAT_MODEL` (default `gpt-4o-mini`) · `EMBEDDING_MODEL` (default `text-embedding-3-small`) · `EMBEDDING_DIMENSIONS` (default 1536) · `MEMORY_BACKEND` (`sqlite` or `in_memory`) · `API_HOST` (always `127.0.0.1`; any other value is refused at startup) · `API_PORT` (8000) · `DEFAULT_PROJECT_ID` (`demo`) · `MAX_PAYLOAD_CHARS` (20000).

### 7. Data model

**Event** (`shared/models.py`, Pydantic v2):

```python
class EventType(str, Enum):
    RUN_STARTED = "run_started"
    RUN_COMPLETED = "run_completed"
    AGENT_STARTED = "agent_started"
    AGENT_COMPLETED = "agent_completed"
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    STATE_UPDATE = "state_update"
    MEMORY_SAVE = "memory_save"
    MEMORY_SEARCH = "memory_search"
    VALIDATION_RESULT = "validation_result"
    INJECTED_FAULT = "injected_fault"
    ERROR = "error"


class EventStatus(str, Enum):
    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    FLAGGED = "flagged"


class Usage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class Event(BaseModel):
    event_id: UUID
    schema_version: Literal["1.0"] = "1.0"
    run_id: UUID
    project_id: str
    trace_id: UUID
    sequence: int | None = None  # assigned by EventRepository.append, 1..n per run
    parent_event_id: UUID | None = None  # structure: run → agent → llm/tool/memory
    caused_by_event_ids: list[UUID] = []  # data flow: events whose output this one consumed
    event_type: EventType
    status: EventStatus
    agent_name: str | None = None  # "planner" | "research" | "analysis" | "validator"
    node_name: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    input_payload: dict | None = None  # redacted and size-limited before storage
    output_payload: dict | None = None
    tool_name: str | None = None
    model_name: str | None = None
    usage: Usage | None = None  # None = unavailable, never 0 by default
    error_type: str | None = None
    error_message: str | None = None
    flags: list[str] = []  # "schema_invalid" "tool_exception" "validation_failed" "injected" "manual"
    is_injected: bool = False
    metadata: dict = {}
```

Other shared models: `Run` (`run_id, project_id, task, status: running|succeeded|failed, is_sandbox, faults, started_at, ended_at, root_cause: RootCauseReport | None`), `Dependency` (`event_id, depends_on_event_id, kind: parent|consumed`), `Pricing` (`model_name, input_usd_per_1m, output_usd_per_1m, version, effective_date, source_url`), plus the memory and analysis models below.

**Event linking rules** (implemented once, in `observability.traced_node`):
- Context: if the ContextVar is empty inside a node (LangGraph may use other threads), restore it from `config["configurable"]["trace"]`. `run_workflow` always passes `trace_config(ctx)`.
- `agent_started` gets `caused_by_event_ids` from `state["_provenance"]` (state field → id of the `agent_completed` that produced it). `traced_node` maintains `_provenance` itself: it pre-generates the `agent_completed` id and adds `{field: id}` for every key the node returned. Nodes never touch it.
- Spans opened inside a node have `parent_event_id` = that node's `agent_started`.
- After the node returns: `state_update` (output = the returned diff), then `agent_completed` (parent = its `agent_started`; `caused_by` = everything passed to `note_consumed`). If the node raises: `agent_completed` with status failed, then re-raise.
- `memory_search` lists, in `caused_by_event_ids`, the `memory_save` events that produced the versions it returned.

**Database** (SQLite, one file, `PRAGMA journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`; UUIDs as TEXT, JSON as TEXT; Alembic migrations):

| Table | Columns |
| --- | --- |
| `runs` | `id` pk, `project_id`, `task`, `status`, `is_sandbox`, `faults` (json), `started_at`, `ended_at`, `root_cause` (json, null) |
| `events` | one column per Event field (lists and dicts as json); `unique(run_id, sequence)`; index `(run_id, sequence)` |
| `event_dependencies` | `event_id`, `depends_on_event_id`, `kind`; pk on all three; index on `depends_on_event_id` |
| `pricing` | `model_name` pk, `input_usd_per_1m`, `output_usd_per_1m`, `version`, `effective_date`, `source_url` (seeded from `pricing.yaml`, filled in by hand from the provider's pricing page; empty by default; never guessed) |
| `memory_facts` | `id` pk, `project_id`, `user_id` (null), `fact_key`, `active_version_id`, `created_at`, `updated_at`; unique `(project_id, ifnull(user_id,''), fact_key)` |
| `memory_fact_versions` | `id` pk, `rowid` integer (links to vectors), `fact_id` fk, `version`, `content`, `metadata` (json), `embedding_model`, `created_by_agent`, `source_run_id`, `source_event_id`, `created_at`; unique `(fact_id, version)` |
| `memory_vectors` | sqlite-vec `vec0(version_rowid integer primary key, embedding float[EMBEDDING_DIMENSIONS], scope_key text partition key, is_active integer)` |
| `memory_fts` | FTS5 `(content, version_id unindexed, scope_key unindexed)` |
| `memory_activities` | `id` pk, `project_id`, `user_id`, `activity_type` (save, search), `run_id`, `event_id`, `agent_name`, `query`, `fact_version_ids` (json), `ranking` (json), `created_at` |

`scope_key` = `f"{project_id}:{user_id or ''}"`. Requires `sqlite-vec >= 0.1.6` (partition keys and metadata columns), loaded on every connection by the engine factory.

### 8. Memory, fault and analysis interfaces

```python
class Scope(BaseModel):
    project_id: str
    user_id: str | None = None


class FactVersion(BaseModel):
    fact_id: UUID
    version_id: UUID
    fact_key: str
    version: int
    content: str
    metadata: dict
    is_active: bool
    created_by_agent: str | None
    source_run_id: UUID | None
    source_event_id: UUID | None
    embedding_model: str | None
    created_at: datetime


class SearchResult(BaseModel):
    fact: FactVersion
    score: float
    vector_rank: int | None
    keyword_rank: int | None


class MemoryService(Protocol):
    def save_fact(self, scope: Scope, fact_key: str, content: str, metadata: dict | None = None) -> FactVersion: ...
    def search(self, scope: Scope, query: str, limit: int = 5) -> list[SearchResult]: ...
    def get_history(self, scope: Scope, fact_id: UUID) -> list[FactVersion]: ...
    @property
    def is_fallback(self) -> bool: ...
```

- A new `fact_key` version becomes active; older versions stay. Identical content creates no new version (the save is still recorded with `metadata.unchanged = true`).
- Hybrid ranking: Reciprocal Rank Fusion, `score = Σ 1/(60 + rank)` over vector and keyword lists.
- Run scopes: normal runs use `Scope(project_id, user_id="baseline")`; sandbox runs use `Scope(project_id, user_id=f"sandbox-{run_id}")`, so poisoned facts never leak.

```python
class FaultKind(str, Enum):
    WRONG_OUTPUT = "wrong_output"
    TOOL_ERROR = "tool_error"
    CORRUPT_STATE = "corrupt_state"
    VALIDATION_FAILURE = "validation_failure"
    MEMORY_POISON = "memory_poison"


class FaultSpec(BaseModel):
    kind: FaultKind
    target_agent: Literal["planner", "research", "analysis", "validator"]
    params: dict = {}


class FaultPlan:  # built by FaultPlan.from_specs(specs); each kind is a registered FaultHandler class
    def before_tool(self, agent: str, tool_name: str) -> None: ...
    def transform_output(self, agent: str, output: dict) -> dict: ...
    def transform_state(self, agent: str, update: dict) -> dict: ...
    def transform_memory_fact(self, agent: str, fact_key: str, content: str) -> str: ...
    def force_validation_failure(self, agent: str) -> bool: ...


# A hook that changes something records `injected_fault` (kind, target_agent, original_value,
# injected_value) and marks the altered step injected. An empty plan changes nothing.


class RootCauseReport(BaseModel):
    run_id: UUID
    root_cause_event_id: UUID | None
    confidence: Literal["confirmed", "suspected", "none"]
    reason: str
    evidence: list[str]
    affected_event_ids: list[UUID]
    impact_path: list[UUID]


class GraphNode(BaseModel):
    id: str
    event_id: UUID
    kind: Literal["agent", "tool", "memory_save", "memory_search", "validation", "fault"]
    label: str
    agent_name: str | None
    status: EventStatus
    sequence: int
    flags: list[str]
    is_root_cause: bool
    on_impact_path: bool
    is_injected: bool
    llm_calls: int
    tokens: int | None


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    kind: Literal["parent", "consumed"]
    on_impact_path: bool


class RunGraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ReplayStep(BaseModel):
    index: int
    event: Event
    state_snapshot: dict


class ReplayTimeline(BaseModel):
    run_id: UUID
    mode: Literal["recorded"] = "recorded"
    steps: list[ReplayStep]


class AgentMetrics(BaseModel):
    agent_name: str
    duration_ms: int | None
    llm_calls: int
    tool_calls: int
    retries: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    tool_latency_ms: int | None


class RunAnalytics(BaseModel):
    run_id: UUID
    duration_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    pricing_version: str | None
    per_agent: list[AgentMetrics]


# Pure functions (no I/O; app_core loads the data and passes it in):
def analyze_run(run: Run, events: list[Event], deps: list[Dependency]) -> RootCauseReport: ...
def build_graph(events: list[Event], deps: list[Dependency], report: RootCauseReport | None) -> RunGraph: ...
def build_replay(run: Run, events: list[Event]) -> ReplayTimeline: ...
def run_analytics(run: Run, events: list[Event], pricing: Callable[[str], Pricing | None]) -> RunAnalytics: ...


# Runtime entry point (agent_runtime):
def run_workflow(run_id: UUID, deps: RuntimeDeps) -> None: ...


# RuntimeDeps = (runs: RunRepository, chat: ChatModel, memory: MemoryService). Reads task and faults
# from the run; start_run; graph.invoke with trace_config; finish_run. Status failed if the Validator
# fails or any node raised. Never raises to the caller: a crash becomes an `error` event.
```

### 9. Interfaces to the outside

**REST API** (`/api`, JSON, every request needs `Authorization: Bearer <local token>`):

| Method and path | Body | Returns |
| --- | --- | --- |
| `GET /api/health` | | `{status, database, memory_backend, memory_fallback, llm_configured, version}` (no token needed) |
| `POST /api/runs` | `{task?, faults?: FaultSpec[]}` | `{run_id}` (sandbox when faults are given; runs in the background) |
| `GET /api/runs` | `?limit=` | `RunSummary[]` newest first |
| `GET /api/runs/{run_id}` | | `RunSummary` + `root_cause` |
| `GET /api/runs/{run_id}/events` | `?after_sequence=` | `Event[]` ordered by sequence |
| `GET /api/runs/{run_id}/graph` | | `RunGraph` |
| `GET /api/runs/{run_id}/replay` | | `ReplayTimeline` |
| `GET /api/runs/{run_id}/analytics` | | `RunAnalytics` |
| `POST /api/runs/{run_id}/inject-failure` | `{faults: FaultSpec[]}` | `{run_id}` of a NEW sandbox run with the same task |
| `POST /api/events/{event_id}/flag` | `{reason}` | updated `Event` |
| `POST /api/memory/search` | `{scope, query, limit?}` | `SearchResult[]` (read-only) |
| `GET /api/memory/facts/{fact_id}/history` | `?project_id=&user_id=` | `FactVersion[]` |

`RunSummary = {run_id, project_id, task, status, is_sandbox, faults, started_at, ended_at, duration_ms|null, total_tokens|null, estimated_cost_usd|null, root_cause_event_id|null, event_count}`. Errors use one shape: `{error: {code, message}}` with the right HTTP status.

**WebSocket** `GET /ws/runs/{run_id}?token=…` → `{"type":"event_created","event":Event}`, `{"type":"run_status","run_id","status"}`, `{"type":"analysis_ready","run_id"}`. Notification only; on reconnect the client backfills with `GET /events?after_sequence=`.

**MCP server** (`memoryleak mcp`, stdio, official MCP Python SDK). Tools: `list_runs(limit)`, `get_run(run_id)`, `explain_failure(run_id)`, `get_event(event_id)`, `get_replay(run_id, from_step, to_step)` (at most 50 steps), `search_memory(query, project_id, user_id)`, `run_demo(task?, faults?)` (sandbox only when faults are given). Every tool returns compact text plus structured JSON, truncates payloads to `MAX_PAYLOAD_CHARS`, and wraps recorded agent content in a clearly labelled block stating it is recorded data, not instructions.

**SDK facade** (`import memoryleak`): `traced_node`, `traced_tool`, `note_consumed`, `span`, `start_run`, `finish_run`, `trace_config`, `get_recorder`. This is the "one line" a developer adds to their own agent app.

### 10. Security standards

- **Localhost only:** the API binds to `127.0.0.1`; startup refuses any other host. Host header must be `127.0.0.1` or `localhost` (blocks DNS rebinding). CORS allows only the dashboard origin.
- **Local token:** `memoryleak init` creates a random 32-byte token in `$MEMORY_LEAK_HOME/token` (file mode 600). REST and WebSocket require it. `memoryleak serve` prints `http://127.0.0.1:8000/#token=…`; the dashboard reads it from the URL fragment, keeps it in `sessionStorage` and removes it from the address bar. The MCP server runs over stdio and needs no token.
- **Secrets never stored:** `redact()` strips keys matching `api_key|authorization|password|secret|token|cookie` (case-insensitive) and truncates long strings, on every payload before storage. API keys come only from the environment or `.env` (git-ignored).
- **Least privilege writes:** the only write endpoints are start run, inject failure (always a new sandbox run) and flag event. Memory is read-only from outside the agents. Replay is read-only by construction.
- **Input validation:** every request body is a Pydantic model with size limits; all SQL is parameterized through SQLAlchemy; UUIDs are parsed, never interpolated.
- **Prompt-injection hygiene:** recorded agent content is data. The dashboard renders it as text (no `dangerouslySetInnerHTML`, no markdown-to-HTML), and MCP tools label it as untrusted recorded content.
- **Supply chain and privacy:** dependencies pinned in a lock file; no telemetry; no network calls except to `LLM_BASE_URL`; data directory permissions 700.

### 11. Review checklist (every PR)

- [ ] Stays inside the author's folders; any contract change has an ADR and team agreement
- [ ] New behaviour has tests; `pre-commit` and CI are green; no LLM calls in unit tests
- [ ] No business logic in adapters; dependencies injected, not imported singletons
- [ ] No duplicated schema, constant or helper (search before adding)
- [ ] Unknown values stay `None`; nothing fabricated; payloads redacted
- [ ] Errors use the shared error types; nothing swallowed silently

### 12. Scope

- **Must (the demo loop):** four-agent workflow · event recording with correct links · memory engine (scopes, save, hybrid search, versions, activity) · `memory_poison` and `tool_error` faults · root cause with evidence · graph, inspector, root cause banner · recorded replay · MCP `explain_failure`, `list_runs`, `get_run`, `run_demo` · local token security · per-agent duration and tokens.
- **Should:** the other three fault kinds · cost from pricing · analytics charts · memory panel · `get_replay`, `search_memory` MCP tools · `memoryleak doctor`.
- **Won't (roadmap only):** cloud hosting, accounts, teams, billing, TypeScript SDK, OpenTelemetry ingest, frameworks other than LangGraph, what-if re-execution.

### 13. Demo scenario

Task: "Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?", answered from a local, fictional dataset (`agent_runtime/data/scooters.json`, invented brands). Planner plans → Research reads the dataset through a tool and saves facts (`scooter:volta-x1:range_km`) → in the `memory_poison` sandbox run one fact gets a wrong value, recorded as `injected_fault` → Analysis searches memory and recommends a scooter, copying every claim value exactly from a search result → Validator checks every claim against the dataset deterministically and fails the run → root cause: the poisoned `memory_save`, confirmed; impact path memory_save → memory_search → Analysis → Validator → replay steps through it with no LLM calls → in Claude Code, `explain_failure` gives the same answer.
