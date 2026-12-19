# ADR 0003: Judgement check, derived memory links, evaluation and LLM timeout

- Status: accepted for v0.2.0 (additive; frontend to pick up the new optional fields)
- Date: 2026-12-19

## Context

v0.1.0 had two blind spots. A run passed if every quoted fact was true even when the choice was
poor. A missing recorded link hid the memory path from root cause. There was also no way to measure
agent quality across runs, and slow local models could exceed a fixed 60-second timeout.

## Decision

1. **Judgement check.** `scooters.json` carries an explicit `selection_rule`. Analysis receives it;
   the Validator enforces it in code (rule 4). A wrong pick fails the run as
   `{fact_key: "recommendation", expected, actual}`.
2. **Derived links.** If a `memory_search`'s recorded results list a version written by a
   `memory_save` of the same run, and the search did not record that link, root cause and the graph
   use it as a derived link. It is never presented as recorded: evidence says so,
   `GraphEdge.derived = true` (new optional field, default false), and trace integrity drops.
3. **Evaluation package** (pure, imports only `shared`): `score_run` and `summarize`;
   `app_core.EvaluationService`; `GET /api/runs/{id}/score`, `GET /api/evals/latest`; MCP
   `score_run`; CLI `score` and `eval`.
4. **`LLM_TIMEOUT_SECONDS`** setting (default 60) for chat and embedding calls.

## Consequences

Additive only: no existing field, route or tool changed meaning. The frontend can show `derived`
edges dashed and add a score panel; generated TypeScript types pick both up from OpenAPI.
