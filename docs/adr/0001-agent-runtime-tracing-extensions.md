# ADR 0001: Tracing extensions the agent runtime needs

- Status: proposed (needs backend + frontend agreement)
- Date: 2026-12-19
- Author: AI agents builder

## Context

The contract names the observability SDK (`span`, `traced_node`, `note_consumed`, …) and the
`FaultPlan` hooks, but not their full signatures. Building the agents surfaced four needs the
contract does not cover:

1. A fault hook must mark *the altered step* injected — sometimes the open span (tool error,
   forced validation), sometimes the agent's output (wrong output, corrupt state), and for
   `memory_poison` a span that has not been opened yet (the next `memory_save`).
2. Analysis must pass its `memory_search` event ids to `note_consumed`, but `MemoryService.search`
   returns `SearchResult`s, which carry no event id.
3. Provenance from *all* state fields over-links (the Validator would appear to consume Research
   directly), which makes the impact path skip the memory search.
4. A field removed by `corrupt_state` disappears from `_provenance`, so the failing agent loses
   its recorded link to the producer.

## Decision

Add to `observability` (backend-owned; specified in `docs/agents/integration-notes.md` §2):
`mark_injected(metadata, target="current"|"next_span")`, `last_event_id(event_type)`,
`record_error(ctx, exc)`, and `traced_node(agent, *, reads=None, writes=())`. Add an optional
`defaults=` keyword to `FaultPlan.from_specs`. Defaults keep the contract behaviour.

## Consequences

- No contract signature changes; all additions are optional.
- Root cause and graph stay "recorded links only": `reads`/`writes` decide which links are
  recorded, never what analysis infers.
- The backend must implement these names before merge (the stand-in is a working reference).
