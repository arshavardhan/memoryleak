# AI agents ↔ backend: merge guide and open contract questions

Branch: `agents/core`. Owner: AI agents builder. Read this before merging into `main`.

The backend was built on another machine, so the agent packages were built against the contract
using **dev-only stand-ins** in `stubs/backend/` (`shared`, `observability`). Nothing in
`packages/` is a copy of backend code.

## 1. Merge checklist

1. Merge `backend/…` first, then `agents/core`.
2. **Delete `stubs/backend/`** — the backend's real `packages/shared` and `packages/observability` win.
3. Make sure the backend's packages provide everything in sections 2 and 3 below (names and behaviour).
   If any differ, tell the AI agents builder; do not edit `packages/agent_runtime|memory|…` to fit.
4. Fold `tools/agents-dev/*` into the root config, then delete the folder:
   - `requirements-agents.txt` → `pyproject.toml` dependencies (+ lock file)
   - `pytest.ini` → `[tool.pytest.ini_options]` (keep the `integration` marker and `-m "not integration"`;
     add `tests/support` to `pythonpath`)
   - `importlinter.ini` → `.importlinter` (the 4 extra contracts are agent-specific and should stay)
   - `ruff.toml`, `mypy.ini` → whatever the backend already has (`[mypy-numpy.*] follow_imports = skip`
     is needed because numpy's stubs use 3.12-only syntax under `python_version = 3.11`)
5. `docs/contracts.md`, `docs/design/hld.md`, `docs/design/lld.md`: if the backend committed them first,
   **keep the backend's copies** (the rule is "first builder copies").
6. Run `pre-commit` and the full suite; all agent tests must still pass against the real backend.

## 2. Observability API the agents use (please implement exactly)

The contract lists the SDK names but not their signatures. The agents rely on these:

| Name | Signature / behaviour |
| --- | --- |
| `start_run` | `start_run(run_id, project_id, *, input=None, recorder=None) -> TraceContext`; records `run_started` with `input_payload=input`; sets the ContextVar |
| `finish_run` | `finish_run(ctx, status: RunStatus, output=None) -> Event`; records `run_completed` (succeeded/failed) |
| `trace_config` | `trace_config(ctx) -> {"configurable": {"trace": ctx}}` |
| `current_context` | `() -> TraceContext \| None`; `ctx.run_id`, `ctx.current_agent.agent_name` are read by the memory service |
| `span` | context manager `span(event_type, *, input=None, tool_name=None, model_name=None, caused_by=(), metadata=None)` yielding a handle with `event_id` (pre-generated; `None` when there is no trace context — then nothing is recorded), `set_output(dict)`, `set_usage(Usage\|None)`, `set_model(str)`, `add_flag(str)`, `add_caused_by(ids)`, `update_metadata(**kw)`, `mark_injected(dict)`, `fail(error_type, message, flags)`. On exception: status failed, `error_type`/`error_message` set, flags from `exc.event_flags`, re-raise. Parent = the current agent's `agent_started` |
| `traced_node` | `traced_node(agent, *, reads=None, writes=())` — contract linking rules, plus: `reads` limits which `_provenance` fields feed `agent_started.caused_by` (default all); `writes` names fields the node is responsible for even if the update omits them (so a field removed by `corrupt_state` still points at its producer). The wrapper takes `(state, config)` |
| `traced_tool` | `traced_tool(name)` — `tool_call` span; adds `tool_exception` on any exception |
| `note_consumed` | `note_consumed(ids)` — adds to the current agent's `agent_completed.caused_by` (None ids ignored) |
| `last_event_id` | `last_event_id(event_type) -> UUID \| None` — id of the most recent recorded event of that type in this run (Analysis uses it to collect its `memory_search` ids) |
| `mark_injected` | `mark_injected(metadata, *, target="current" \| "next_span")` — `current`: innermost open span, else the current agent's `state_update` + `agent_completed`; `next_span`: the next span the agent opens (the poisoned `memory_save`). Sets `is_injected`, flag `injected`, merges metadata |
| `record_error` | `record_error(ctx, exc) -> Event` — `error` event, `caused_by = [ctx.last_failed_event_id]` when known |
| `InMemoryRecorder`, `get_recorder`, `set_recorder` | as in the stand-in |

Payloads are made JSON-safe and passed through `redact()` before the recorder sees them.
The stand-in's implementation (`stubs/backend/observability/__init__.py`, about 500 lines) is a working
reference the backend may reuse.

## 3. Shared definitions the agents assume

- `RunStatus(str, Enum)`: `running | succeeded | failed` (the port uses the name `RunStatus`).
- `AgentName = Literal["planner","research","analysis","validator"]` used by `FaultSpec.target_agent`.
- **Not defined in the contract** (please confirm or replace): `VersionMeta` (`created_by_agent`,
  `source_run_id`, `source_event_id`, `embedding_model`, `metadata`) and `MemoryActivity` (one
  `memory_activities` row). See `stubs/backend/shared/models.py`.
- `shared.errors`: `MemoryLeakError` with class attribute `event_flags: tuple[str, ...]`,
  `ProviderError`, `SchemaInvalidError` (`event_flags = ("schema_invalid",)`), `ValidationError`.
  `memory.EmbeddingError` subclasses `ProviderError`.

## 4. Wiring in `app_core.container.build_container`

```python
from agent_runtime import OpenAICompatibleChatModel, RuntimeDeps, run_workflow
from causal_analysis import analyze_run, build_graph
from memory import make_memory_service

memory = make_memory_service(settings, engine, recorder)          # SQLite or in-memory per MEMORY_BACKEND
chat = OpenAICompatibleChatModel.from_settings(settings)
runtime = RuntimeDeps(runs=run_repo, chat=chat, memory=memory)

# RunService.start(task, faults):
#   run_id = run_repo.create(project_id, task or load_dataset().default_task, faults, is_sandbox=bool(faults))
#   worker thread: run_workflow(run_id, runtime)        # never raises; calls run_repo.finish itself
#                  report = analyze_run(run_repo.get(run_id), events.list(run_id), events.dependencies(run_id))
#                  run_repo.set_root_cause(run_id, report)
```

`run_workflow` calls `RunRepository.finish(run_id, status)` itself (only it knows the verdict), so
`RunService` should not finish the run again.

## 5. Memory tables (review of the backend migration)

`packages/memory/storage/schema.py::memory_ddl(dimensions)` is the one source of the memory DDL.
Please have the Alembic migration `op.execute()` each statement instead of re-typing them. What the
repository relies on, so check these if the migration is hand-written:

- `memory_fact_versions.rowid` is an explicit `INTEGER NOT NULL UNIQUE` column (assigned as
  `max(rowid)+1` inside the write transaction) linking to `memory_vectors.version_rowid`.
- `memory_facts` unique index on `(project_id, ifnull(user_id,''), fact_key)`.
- `memory_vectors` = `vec0(version_rowid integer primary key, embedding float[N], scope_key text partition key, is_active integer)`,
  N = `EMBEDDING_DIMENSIONS`. **Changing the embedding model/dimensions needs a new table.**
- `memory_fts` = FTS5 `(content, version_id UNINDEXED, scope_key UNINDEXED)`; old versions keep
  their FTS rows (history) and are excluded by joining on `active_version_id`.
- `memory_activities` has a CHECK on `activity_type IN ('save','search')` and indexes on scope and `run_id`.
- The engine must load sqlite-vec (≥ 0.1.6) on every connection, as the contract says.
- Concurrency: writes use SQLAlchemy's default deferred transaction. With MCP and the API writing to
  the same file, consider `BEGIN IMMEDIATE` for write transactions in the engine factory.

## 6. Contract questions (need team agreement — nothing was changed on my own)

1. **`POST /api/memory/search` is "read-only"**, but `MemoryService.search` writes a
   `memory_activities` search row (the contract requires that for agent searches). Options: accept
   the row (it carries no run/event and is useful forensics), or add a `record_activity: bool` arg.
2. `DefaultMemoryService(repo, embedder, recorder)`: the `recorder` is accepted but unused, because
   spans record through the trace context's recorder. Keep for symmetry, or drop from the contract?
3. `FaultPlan.from_specs(specs, defaults=None)`: added an optional `defaults` keyword so the runtime,
   which knows the dataset, supplies "the right answer's `range_km`" for `memory_poison`.
   Backward compatible with the contract signature.
4. `run_started.input_payload` shape is `{"state": {...}, "faults": [...], "is_sandbox": bool, "scope": {...}}`.
   Replay reads `input["state"]` (falls back to the whole input).
5. Validator checks two deterministic rules beyond "each claim matches the dataset", otherwise
   `wrong_output` could never fail: the recommended scooter must be the one the detail claims are
   about, and must be within budget. Failures use the same `{fact_key, expected, actual}` shape
   (`fact_key = "recommendation"` for the first rule).
6. Analysis claims: the prompt requires `price_inr` and `range_km` for **every** scooter, plus detail
   fields for the recommended one. This keeps `memory_poison` detectable even when the poisoned
   value changes which scooter the model recommends.
7. `affected_event_ids` = descendants along `consumed` edges ∪ the impact path (minus the root).
   Walk-back and path use `parent` + `consumed` + agent containment (a step → its agent's
   `agent_completed`), which is the inverse of rule 3c in the AI agents prompt.
8. Analytics/graph conventions for empty sets: an agent with no LLM calls has `tokens = 0` and
   cost `0.0` (true, not fabricated); `tool_latency_ms = None` when it made no tool calls.
9. Prompt files: one per agent that calls a model (`planner.md`, `analysis.md`). Research and Validator
   are deterministic and have no prompt.

## 7. Not verified here

- **Real-model runs**: `tests/integration/test_real_model.py` (5 healthy + 5 poisoned in a row) needs
  `LLM_API_KEY` or `LLM_BASE_URL` and was **not run** in this build environment. Run it once keys are set.
- Behaviour against the backend's real `observability`/`event_store` (covered by section 2 once merged).
