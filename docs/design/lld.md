# Low-level design (LLD)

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
    def append(self, event: Event) -> Event: ...                 # assigns sequence, writes dependencies
    def list(self, run_id: UUID, after_sequence: int | None = None) -> list[Event]: ...
    def get(self, event_id: UUID) -> Event | None: ...
    def dependencies(self, run_id: UUID) -> list[Dependency]: ...
    def add_flag(self, event_id: UUID, flag: str, reason: str) -> Event: ...

class PricingRepository(Protocol):
    def get(self, model_name: str) -> Pricing | None: ...

class MemoryRepository(Protocol):        # implemented by memory (SQLite) and memory (in-memory)
    def upsert_version(self, scope: Scope, fact_key: str, content: str, embedding: list[float],
                       meta: VersionMeta) -> FactVersion: ...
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

