# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com); versions: SemVer.

## [0.2.0] - 2026-12-19

### Added
- Evaluation: per-run scorecard (claim accuracy, grounding, coverage, retrieval recall, decision, trace integrity, fault detection, root-cause correctness, 0-100 quality score) and a benchmark with pass/fail thresholds: `memoryleak score`, `memoryleak eval`, `GET /api/runs/{id}/score`, `GET /api/evals/latest`, MCP `score_run`.
- Judgement check: the dataset's `selection_rule` is given to Analysis and enforced by the Validator.
- Derived memory links: a missing search→save link is read off the search's recorded results, labelled as derived in evidence and on the graph (`GraphEdge.derived`).
- `LLM_TIMEOUT_SECONDS` setting; local Ollama setup (`scripts/setup_ollama.sh`, pinned versions) ending in `memoryleak eval`.
- `docs/design/agents-lld.md`: workflow, memory save/search, classes, root-cause walk (Mermaid); `docs/evaluation.md`; ADR 0003.

### Fixed
- A correct-facts-but-wrong-choice answer no longer passes.
- `memoryleak eval` rejects out-of-range options with a usage error.

## [0.1.0] - 2026-12-19

### Added
- Shared kernel: contract models and ports, `Settings` (localhost-only, home 700, secret API key), error hierarchy, `redact()`.
- Event store: SQLite engine (WAL, sqlite-vec, `BEGIN IMMEDIATE` writes), Alembic migration 0001 (all tables incl. vec0 + FTS5), run/event/pricing repositories, `pricing.yaml` seeding (empty by default).
- Observability + `memoryleak` SDK: trace context, `RepositoryRecorder`/`InMemoryRecorder`/`NoOpRecorder`, spans, `traced_node`, `traced_tool`, `note_consumed`; contract linking rules proven on a real LangGraph graph, across threads.
- AI agents: four-agent LangGraph workflow, fictional scooter dataset, OpenAI-compatible chat adapter, five fault kinds, memory engine (scopes, versions, RRF hybrid search, activity), root cause + graph, recorded replay, analytics; shared fixture runs for the frontend.
- Application core: one composition root, `RunService` (bounded pool of 2, stores the root cause), `QueryService` (incl. deterministic `explain_failure`), `MemoryQueryService`.
- REST + WebSocket API with token, Host allowlist, strict CORS, body limit, security headers, one error shape; serves the built dashboard.
- MCP server (stdio, MCP SDK 2.x): 7 tools with recorded-data labelling and truncation.
- CLI: `init`, `serve`, `mcp`, `run-demo`, `explain`, `doctor`; `scripts/reset_demo.py`, `scripts/seed_pricing.py`.
- Quality gates: ruff, mypy --strict, import-linter (7 contracts), pytest, pre-commit, GitHub Actions; `requirements.lock`.

### Not verified in this build
- Real-model runs (`pytest -m integration`) need a key; the React dashboard is the frontend builder's.
