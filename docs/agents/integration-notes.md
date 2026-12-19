# AI agents ↔ backend: integration record and open contract questions

How the AI-agent packages meet the backend, and the questions still open for the team.

## 1. Status: merged into `backend/core`

The stand-ins were promoted to the real `packages/shared` and `packages/observability`, the dev
tooling was folded into `pyproject.toml`, `.importlinter` and `.pre-commit-config.yaml`, and the
agent packages now run against the real event store, migrations and composition root. The
signatures below are recorded in `docs/adr/0002-agent-runtime-tracing-extensions.md`.

## 2. Observability API the agents use (implemented)

The contract lists the SDK names but not their signatures. These are the ones in use:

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
The implementation is `packages/observability/__init__.py`; it is the
single place the linking rules live.

## 3. Shared definitions the agents assume

- `RunStatus(str, Enum)`: `running | succeeded | failed` (the port uses the name `RunStatus`).
- `AgentName = Literal["planner","research","analysis","validator"]` used by `FaultSpec.target_agent`.
- **Not defined in the contract** (please confirm or replace): `VersionMeta` (`created_by_agent`,
  `source_run_id`, `source_event_id`, `embedding_model`, `metadata`) and `MemoryActivity` (one
  `memory_activities` row). See `packages/shared/models.py`.
- `shared.errors`: `MemoryLeakError` (`code`, `event_flags`) → `NotFound`, `ValidationFailed`,
  `ScopeViolation`, `Unauthorized`, `ProviderError` → `EmbeddingError`, `SchemaInvalidError`
  (`event_flags = ("schema_invalid",)`). The API maps each to one HTTP status.

## 4. Wiring in `app_core.container.build_container` (as built)

```python
from agent_runtime import OpenAICompatibleChatModel, RuntimeDeps, run_workflow
from causal_analysis import analyze_run, build_graph
from memory import make_memory_service

memory = make_memory_service(settings, engine, recorder, embedder)  # SQLite or in-memory per MEMORY_BACKEND
chat = chat or OpenAICompatibleChatModel.from_settings(settings)
runtime = RuntimeDeps(runs=run_repo, chat=chat, memory=memory, recorder=recorder)

# RunService.start(task, faults):
#   run_id = run_repo.create(project_id, task or load_dataset().default_task, faults, is_sandbox=bool(faults))
#   worker thread: run_workflow(run_id, runtime)        # never raises; calls run_repo.finish itself
#                  report = analyze_run(run_repo.get(run_id), events.list(run_id), events.dependencies(run_id))
#                  run_repo.set_root_cause(run_id, report)
```

`run_workflow` calls `RunRepository.finish(run_id, status)` itself (only it knows the verdict), so
`RunService` should not finish the run again.

## 5. Memory tables (reviewed: migration 0001 executes `memory_ddl`)

`packages/memory/storage/schema.py::memory_ddl(dimensions)` is the one source of the memory DDL.
Migration `0001` executes it with the configured dimensions. What the repository relies on:

- `memory_fact_versions.rowid` is an explicit `INTEGER NOT NULL UNIQUE` column (assigned as
  `max(rowid)+1` inside the write transaction) linking to `memory_vectors.version_rowid`.
- `memory_facts` unique index on `(project_id, ifnull(user_id,''), fact_key)`.
- `memory_vectors` = `vec0(version_rowid integer primary key, embedding float[N], scope_key text partition key, is_active integer)`,
  N = `EMBEDDING_DIMENSIONS`. **Changing the embedding model/dimensions needs a new table.**
- `memory_fts` = FTS5 `(content, version_id UNINDEXED, scope_key UNINDEXED)`; old versions keep
  their FTS rows (history) and are excluded by joining on `active_version_id`.
- `memory_activities` has a CHECK on `activity_type IN ('save','search')` and indexes on scope and `run_id`.
- The engine must load sqlite-vec (≥ 0.1.6) on every connection, as the contract says.
- Concurrency: every write (events, runs, memory) goes through `event_store.write_transaction`
  (`BEGIN IMMEDIATE`); a two-process test proves unique event sequences.

## 6. Contract questions (need team agreement — nothing was changed on my own)

1. **`POST /api/memory/search` is "read-only"**, but `MemoryService.search` writes a
   `memory_activities` search row (the contract requires that for agent searches). Options: accept
   the row (it carries no run/event and is useful forensics), or add a `record_activity: bool` arg.
2. `DefaultMemoryService(repo, embedder, recorder)`: the `recorder` is accepted but unused, because
   spans record through the trace context's recorder. Keep for symmetry, or drop from the contract?
3. `FaultPlan.from_specs(specs, defaults=None)`: added an optional `defaults` keyword so the runtime,
   which knows the dataset, supplies "the right answer's `range_km`" for `memory_poison`.
   Backward compatible with the contract signature.
4. `run_started.input_payload` shape is `{"task", "state": {...}, "faults": [...], "is_sandbox": bool, "scope": {...}}`.
   Replay reads `input["state"]` (falls back to the whole input).
5. Validator checks three deterministic rules beyond "each claim matches the dataset": the
   recommendation must be within budget, the detail claims must describe it, and it must be the
   dataset's `selection_rule` pick (ADR 0003). Failures use the same `{fact_key, expected, actual}`
   shape (`fact_key = "recommendation"`).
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

## 7. Changes in 0.3 that the frontend must know (ADR 0004)

- **More nodes per run:** `node_name` is one of `planner`, `plan_gate`, `research`,
  `research_worker` (one per scooter, running in parallel), `research_join`, `research_gate`,
  `analysis`, `analysis_gate`, `approval`, `validator`. `agent_name` groups them: all research nodes
  have agent `research`; each gate is its own agent.
- **Several `validation_result` events per run.** The final verdict comes from the `validator`
  node's event, or from `run_completed.output_payload.validation`. That validation has `halted_at`
  when a gate stopped the run early.
- **Gate result status:**
  - `succeeded`: the gate passed.
  - `flagged` with flag `gate_retry`: the step was sent back with feedback.
  - `failed` with flag `validation_failed`: attempts ran out.
- **`metadata.step` and `metadata.attempt`** are on events inside gated steps. Show "attempt 2" on
  retried nodes. Graph labels already read `analysis (attempt 2)`, `research_worker volta-x1`.
- **Paused runs:** status `running` with `awaiting_approval: true` and no `run_completed`. Show
  Approve/Reject buttons that call `POST /api/runs/{id}/approve` with `{decision, note}`.
- **Crashed runs:** a failed run can be resumed with `POST /api/runs/{id}/resume`. It returns 422 with
  the reason when there is nothing to resume. Events continue the same sequence. A `state_update`
  with `metadata.resumed` marks where it continued.
- **Analytics:** there is one `per_agent` row per agent name, with new `executions` and `attempts`.
  `duration_ms` is busy time, where parallel workers count once.
- **Memory search results** carry `similarity` (0–1). The request accepts `filter`, `threshold` and
  `include_forgotten`.
- Fixtures in `tests/fixtures/runs/` were regenerated with the new shapes. A healthy run has 70
  events.

### Changes in 0.4 (ADR 0005)

- `POST /api/runs/{id}/cancel` (202 `{run_id, was_awaiting_approval}`; 422 if the run already
  finished). Runs carry `cancel_requested`. Show a Cancel button on running or paused runs.
- New flags to show:
  - `cancelled`, `limit_exceeded` and `orphaned` on the step or error that stopped a run;
  - `guardrail_blocked` (an input-guard `validation_result` with `output.blocked[]`);
  - `guardrail_redacted`.
- New fault kind `prompt_injection` (target `research`) for the fault picker, and a new fixture
  `prompt_injection.json`.
- A failed `llm_call` with `metadata.recovered_by = "fallback_model"` was redone by the fallback
  model. Show it as recovered, not as a failure.

### Changes in 0.5 (ADR 0006): one endpoint per screen element

| Screen | Endpoint |
| --- | --- |
| Overview metrics, charts, insights, latest failure | `GET /api/overview?days=7` (or 30, 90) |
| Recent executions search and filter tabs | `GET /api/runs?q=…&status=failed&limit=…&offset=…`. Tab counts are in `overview.totals` |
| Run header, Export JSON | `GET /api/runs/{id}`, `GET /api/runs/{id}/export` |
| Root cause card | `GET /api/runs/{id}/explain` (`title`, `description`, `affected_steps`) |
| Execution graph | `GET /api/runs/{id}/graph` (edges have `label`) |
| Event inspector | `GET /api/events/{id}/detail`. For "View in memory ledger", call `GET /api/memory/facts/{memory.fact_id}/history?project_id=…&user_id=…` using `memory.scope` |
| Timeline, State Changes, Analytics tabs | `/events`, `/replay`, `/analytics` |
| Data Lineage tab | `GET /api/runs/{id}/lineage` |
| Failure Impact tab | `GET /api/runs/{id}/impact` |
| Memory tab | `GET /api/runs/{id}/memory` |
| Memory page | `GET /api/memory/facts?project_id=demo&user_id=baseline&q=` |
| Connect page | `GET /api/connect` |
| Version in the sidebar | `GET /api/health` → `version` |

Costs are `null` until `pricing.yaml` has prices for the models. Show "Unavailable", not "$0".

## 8. Not verified here

- **Real-model runs**: `tests/integration/test_real_model.py` (5 healthy + 5 poisoned in a row) needs
  `LLM_API_KEY` or `LLM_BASE_URL` and was **not run** in this build environment. Run it once keys are set.
- The React dashboard (`apps/web`) is the frontend builder's; the API serves it once built.
