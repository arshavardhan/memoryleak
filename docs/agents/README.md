# AI agents section

| Package | What it does | Tests |
| --- | --- | --- |
| `failure_injection` | `FaultPlan` + one registered `FaultHandler` per `FaultKind` (all five) | `packages/failure_injection/tests` |
| `agent_runtime` | Four LangGraph agents (Planner → Research → Analysis → Validator), fictional dataset, `search_products` tool, OpenAI-compatible `ChatModel`, prompts, `run_workflow` | `packages/agent_runtime/tests`, `tests/agents`, `tests/integration` |
| `memory` | Scoped, versioned facts; SQLite (sqlite-vec + FTS5) and in-memory repositories; RRF hybrid search; activity rows | `packages/memory/tests` (5 files, SQLite + in-memory) |
| `causal_analysis` | `analyze_run`, `build_graph` (pure) | `packages/causal_analysis/tests` |
| `replay` | `build_replay` (pure, read-only) | `packages/replay/tests` |
| `analytics` | `run_analytics` (pure) | `packages/analytics/tests` |

Shared fixture runs for the frontend: `tests/fixtures/runs/*.json` (`index.json` lists them). Each
holds `run`, `events`, `dependencies` and `expected.{root_cause, graph, replay, analytics}` exactly
as the API returns them. IDs and timestamps are normalised (stable across regenerations; durations
are synthetic: 100 ms per event, 40 ms per span). Regenerate with
`PYTHONPATH=packages:stubs/backend:tests/support python scripts/generate_fixture_runs.py`.

## Run the checks

```bash
pip install -r tools/agents-dev/requirements-agents.txt
tools/agents-dev/check.sh                       # ruff, mypy --strict, import-linter, pytest
# real provider (needs LLM_API_KEY, or LLM_BASE_URL=http://localhost:11434/v1 for Ollama):
PYTHONPATH=packages:stubs/backend:tests/support pytest -c tools/agents-dev/pytest.ini -m integration
```

## Definition of done

- [x] All five fault kinds as registered handlers; an empty plan changes nothing
- [x] Four agents run from `run_workflow`; every node, model call, tool call and memory operation recorded
- [ ] 5 healthy runs pass and 5 `memory_poison` runs fail in a row with a **real model** — test written, needs keys
- [x] Memory engine: all five test files pass on SQLite; scope isolation proven; poisoned facts stay in sandbox scopes
- [x] Embedding and model failures are visible errors; nothing fake is stored
- [x] Root cause names the poisoned `memory_save` as confirmed, with evidence and the full impact path
- [x] Graph, replay and analytics are pure, depend only on `shared`, and never invent data
- [x] Shared fixture runs committed for the frontend; mypy strict and import-linter green

Merging with the backend: read [integration-notes.md](integration-notes.md) first.
