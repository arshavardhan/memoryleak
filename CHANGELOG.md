# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com); versions: SemVer.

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
