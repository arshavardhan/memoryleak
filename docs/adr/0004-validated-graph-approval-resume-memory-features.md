# ADR 0004: Validated LangGraph workflow, human approval, resume, and local memory features

- Status: accepted
- Date: 2026-12-19
- Builds on: ADR 0002 (tracing extensions), ADR 0003 (judgement check, evaluation)

## Context

The v0.2 workflow was a straight line: Planner → Research → Analysis → Validator. A small local model
(`qwen2.5:3b`/`7b`) sometimes returns a reply that breaks the schema or the selection rule. In v0.2
that ended the run with nothing more to learn. Research also did its lookups one after another, a
crash lost the whole run, and nobody could check an answer before the Validator ran. LangGraph already
offers what fixes this: conditional edges, `Send` fan-out, checkpointers and `interrupt`.

We also read Supermemory's public docs for memory ideas (graph memory, search, user profiles,
filtering). The contract says we do **not** use Supermemory or any external memory service, so
only the ideas are taken, built locally with no API keys.

## Decision

### 1. A gate after every step, with conditional retries

`plan_gate`, `research_gate` and `analysis_gate` are deterministic checks (no LLM) that see only what
the step had: the plan, the saved facts, and the facts Analysis *retrieved*. Ground truth stays with
the Validator. A gate records a `validation_result`: succeeded on pass, flagged `gate_retry` on a
retry, failed `validation_failed` once attempts run out (`AGENT_MAX_ATTEMPTS`, default 2).

Conditional edges route each outcome: pass → the next step; retry → back to the step with the
problems as `feedback`, which the step's prompt shows as `previous_attempt_problems`; fail → END, with
`validation.halted_at` naming the gate.

A reply that breaks the schema becomes the step's `step_errors[step]`, and the gate retries it.
`ProviderError` (the model server is down) still crashes the run, so resume can recover it.

### 2. Parallel research (`Send`)

`research` finds the products. `research_worker` runs once per product in parallel and saves its 5
facts. `research_join` collects the current attempt's results into `facts`.

To make tracing safe in parallel, the agent-frame and span stacks moved from `TraceContext` to
context variables. `TraceContext.emit` takes a lock, and each frame keeps its own "last event of a
type". `_provenance` became a reducer field (`observability.merge_provenance`); a field that parallel
workers write keeps a list of producers. `traced_node` records each update's merge rules in
`state_update.metadata.merge`, and `replay.apply_update` follows them.

### 3. Steps and attempts on events

`traced_node(..., step=, counts_attempt=)` stamps `metadata.step` and `metadata.attempt` on every
event recorded inside a node. Root cause treats events from an attempt that a gate rejected as
**superseded**: they are never the terminal failure or the root. Retries are listed in the evidence.

Scoring adds four per-run fields: `step_attempts`, `gate_rejections`, `first_pass` and
`memory_drift`. The benchmark adds `first_pass_rate` and `mean_step_attempts`. Analytics returns
one row per agent, with `executions`, `attempts` and busy time; parallel workers count only once.

### 4. Checkpointer, human approval and resume

A `SqliteSaver` writes to `$MEMORY_LEAK_HOME/checkpoints.db` (mode 600), using `thread_id = run_id`.
This file is separate from the event store, because the event store stays the system of record and
replay still reads only events.

With `require_approval`, an `approval` node calls `interrupt()` before the Validator. The run
stays `running` with `awaiting_approval = true`. A person's decision (`POST /api/runs/{id}/approve`
or `memoryleak approve`) resumes it:
- **reject** fails the run with a failed `validation_result` flagged `rejected_by_reviewer`, carrying the reviewer's note;
- **approve** continues to the Validator.

The decision is deliberately **not** offered as an MCP tool: an approval should come from a person,
not from another agent.

A crashed run can be resumed with `POST /api/runs/{id}/resume` or `memoryleak resume`. It continues
from the last checkpoint and does not repeat completed steps.

`observability.resume_run` reuses the run's original `run_started` id and trace id, which are kept
in the checkpoint state as `_trace`. A `state_update` with `metadata.resumed` marks the point where
the run continued. Root cause ignores failures recorded before the latest resume, because the
resume recovered from them.

### 5. Memory features taken from Supermemory's docs (local)

| Supermemory idea (docs) | Local implementation |
| --- | --- |
| Relationships: *updates* (new fact replaces the old for search, history kept) | a new value for a key records `relation: "updates"`, `updates_version_id`, `previous_content` |
| Forgetting / time-based expiry; search excludes forgotten unless asked | `save_fact(..., expires_at=)`; search skips expired versions unless `include_forgotten`; history keeps them |
| Search `threshold` (0–1) and `similarity` on results | cosine similarity from sqlite-vec on every result; `threshold` drops weaker results |
| Metadata filters `{field, operator, value}`, `and`/`or`, depth ≤ 5, ≤ 200 operands, operators `eq neq gt gte lt lte contains notContains arrayContains arrayNotContains` | the same shape, validated, applied to version metadata (plus `fact_key`, `created_by_agent`, `version`) |
| (new for MEMORY LEAK) | **baseline drift**: a save to a `sandbox-*` scope whose value differs from the `baseline` scope's current value is marked `diverges_from_baseline`; the analysis gate reports it as a `memory_drift` warning |

Analysis now filters its searches to the fact keys Research saved in the same run.

We did not adopt query rewriting or reranking with an LLM, because they need a model call on every
search. We also did not add profiles, because there are no users in a local single-user tool.

### Contract impact (all additive)

- Models:
  - `Run.require_approval` and `Run.awaiting_approval`; `RunStatus` is unchanged, and a paused run is `running`.
  - `SearchResult.similarity`.
  - `AgentMetrics.executions` and `AgentMetrics.attempts`.
  - `RunSummary.require_approval` and `RunSummary.awaiting_approval`.
- Ports:
  - `MemoryService.search` gains keyword-only `filter`, `threshold` and `include_forgotten`.
  - `MemoryService.save_fact` gains `expires_at`.
  - `RunRepository` gains `set_awaiting_approval` and `reopen`, and `create` gains `require_approval`.
  - `MemoryRepository` gains `similarities`.
- Migration `0002` adds two integer columns to `runs`, with default 0.
- API:
  - `POST /api/runs` takes `require_approval`.
  - New routes: `POST /api/runs/{id}/approve` and `POST /api/runs/{id}/resume`.
  - `POST /api/memory/search` takes `filter`, `threshold` and `include_forgotten`.
- CLI: `approve`, `resume`, and `run-demo --require-approval`.
- MCP: `search_memory(min_similarity)`.
- Settings: `AGENT_MAX_ATTEMPTS` (default 2) and `AGENT_MAX_CONCURRENCY` (default 4).
- Event shapes:
  - Gate events are `validation_result` events whose `node_name` is the gate.
  - Workers are agent `research` with node `research_worker`.
- For the frontend: a run now has several `validation_result` events. The final verdict is in the
  `validator` node's result, or in `run_completed.output.validation`.

## Consequences

- More runs pass on small local models, since one slip is retried with exact feedback. A persistent
  problem now halts at the step that caused it, before a later step crashes on bad input.
- Runs record more events. A healthy run records 70 events instead of 43.
- Fixture runs use `max_concurrency = 1`, so they stay byte-for-byte deterministic. Real runs execute
  research in parallel.

## Sources

The Supermemory documentation at https://supermemory.ai/docs, read on 2026-12-19. The pages used
were the overview, graph memory, search (recall), user profiles, and filtering.
