# ADR 0002: Tracing and runtime details the contract leaves open

- Status: accepted for v0.1.0 (to be skimmed by all three builders)
- Date: 2026-12-19
- Authors: AI agents builder, backend builder

## Context

The contract names the observability SDK and the runtime entry point but not every signature.
Building both sides surfaced these needs:

1. A fault hook must mark *the altered step* injected: sometimes the open span (tool error, forced
   validation), sometimes the agent's output (wrong output, corrupt state), and for `memory_poison`
   a span that is not open yet (the next `memory_save`).
2. Analysis must pass its `memory_search` event ids to `note_consumed`, but `SearchResult` carries
   no event id.
3. Provenance from *all* state fields over-links (the Validator would appear to consume Research
   directly) and hides the memory path; a field removed by `corrupt_state` loses its producer link.
4. The composition root must give runs its recorder without relying on a process-global.

## Decision (all additions are optional; contract defaults are unchanged)

| Name | Signature / behaviour |
| --- | --- |
| `start_run` | `start_run(run_id, project_id, *, input=None, recorder=None)`. The caller (which already loaded the run) passes `input = {"task", "faults", "is_sandbox", "state", "scope"}`; `start_run` never creates a run. |
| `span` | handle with `event_id` (pre-generated; `None` without a trace context, then nothing is recorded), `set_output`, `set_usage`, `set_model`, `add_flag`, `add_caused_by`, `update_metadata`, `mark_injected`, `fail` |
| `traced_node` | `traced_node(agent, *, reads=None, writes=())`: `reads` limits which `_provenance` fields feed `agent_started.caused_by`; `writes` keeps the producer link for a field the node owns even when it is removed |
| `mark_injected` | `mark_injected(metadata, *, target="current" \| "next_span")` |
| `last_event_id` | `last_event_id(event_type) -> UUID \| None` in the current run |
| `record_error` | `record_error(ctx, exc)`: `error` event caused by the last failed event |
| Recorders | `RepositoryRecorder(events, max_chars)`, `InMemoryRecorder`, `NoOpRecorder`; each calls `prepare_event` (JSON-safe + `redact()`), so every writer redacts |
| `RuntimeDeps` | `(runs, chat, memory, recorder=None)`; `None` falls back to `get_recorder()` |
| `FaultPlan.from_specs` | `from_specs(specs, defaults=None)`: per-kind default params supplied by the runtime |
| `make_memory_service` | `make_memory_service(settings, engine, recorder, embedder=None)` |
| Errors | `MemoryLeakError` (with `code`, `event_flags`) → `NotFound`, `ValidationFailed`, `ScopeViolation`, `Unauthorized`, `ProviderError` → `EmbeddingError`, `SchemaInvalidError` |
| Undefined models | `VersionMeta`, `MemoryActivity` (fields follow the `memory_*` tables) |

## Consequences

- No contract signature changes. Root cause and graph stay "recorded links only": `reads`/`writes`
  decide which links are recorded, never what analysis infers.
- Open team questions (not changed unilaterally) are listed in `docs/agents/integration-notes.md` §6.
