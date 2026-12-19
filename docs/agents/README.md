# AI agents section

| Package | What it does | Tests |
| --- | --- | --- |
| `failure_injection` | `FaultPlan` + one registered `FaultHandler` per `FaultKind` (all five) | `packages/failure_injection/tests` |
| `agent_runtime` | Validated LangGraph workflow (Planner → Research ×N in parallel → Analysis → Validator, a gate with one retry after each step, optional human approval, SQLite checkpointer and resume; ADR 0004), fictional dataset, `search_products` tool, OpenAI-compatible `ChatModel`, prompts, `run_workflow` | `packages/agent_runtime/tests`, `tests/agents`, `tests/integration` |
| `memory` | Scoped, versioned facts; SQLite (sqlite-vec + FTS5) and in-memory repositories; RRF hybrid search; activity rows | `packages/memory/tests` (5 files, SQLite + in-memory) |
| `causal_analysis` | `analyze_run`, `build_graph` (pure) | `packages/causal_analysis/tests` |
| `replay` | `build_replay` (pure, read-only) | `packages/replay/tests` |
| `analytics` | `run_analytics` (pure) | `packages/analytics/tests` |
| `evaluation` | `score_run`, `summarize` (pure): scorecards and benchmark | `packages/evaluation/tests` |

Internals with diagrams: [design/agents-lld.md](../design/agents-lld.md). Metrics: [evaluation.md](../evaluation.md).

Shared fixture runs for the frontend: `tests/fixtures/runs/*.json` (`index.json` lists them). Each
holds `run`, `events`, `dependencies` and `expected.{root_cause, graph, replay, analytics}` exactly
as the API returns them. IDs and timestamps are normalised (stable across regenerations; durations
are synthetic: 100 ms per event, 40 ms per span). Regenerate with
`python scripts/generate_fixture_runs.py`.

## Run the checks

```bash
pre-commit run --all-files      # ruff, mypy --strict, import-linter, pytest
pytest -m integration           # real provider (LLM_API_KEY, or LLM_BASE_URL for Ollama)
```

## Definition of done

- [x] All five fault kinds as registered handlers; an empty plan changes nothing
- [x] Four agents run from `run_workflow`; every node, model call, tool call and memory operation recorded
- [ ] 5 healthy runs pass and 5 `memory_poison` runs fail in a row with a **real model**: run `memoryleak eval` (or `pytest -m integration`) with a key or Ollama
- [x] Memory engine: all five test files pass on SQLite; scope isolation proven; poisoned facts stay in sandbox scopes
- [x] Embedding and model failures are visible errors; nothing fake is stored
- [x] Root cause names the poisoned `memory_save` as confirmed, with evidence and the full impact path
- [x] Graph, replay and analytics are pure, depend only on `shared`, and never invent data
- [x] Shared fixture runs committed for the frontend; mypy strict and import-linter green

Integration record and open contract questions: [integration-notes.md](integration-notes.md).
