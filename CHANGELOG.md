# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com); versions: SemVer.

## [0.5.0] - 2026-12-19

### Added
- Backend for the dashboard screens (ADR 0006):
  - `GET /api/overview?days=7|30|90`: key metrics, daily usage, insights, latest failure;
  - run list search, status filter and paging (`q`, `status`, `offset`), with fault labels and root cause title, confidence and affected steps on every row;
  - `GET /api/runs/{id}/impact`: root cause card, then direct and downstream impact;
  - `GET /api/runs/{id}/lineage`, `/memory`, `/export` (JSON download);
  - `GET /api/events/{id}` and `/detail` (event inspector);
  - `GET /api/memory/facts` (memory ledger);
  - `GET /api/connect` (MCP, API and SDK setup; never the token).
- Recorded savings (migration `0004`): tokens and cost avoided by serving a recorded replay, or by resuming a crashed run instead of repeating its completed steps. Cost stays `null` when unpriced.
- `explain` returns `title`, `description` and `affected_steps`. Graph edges carry labels such as `consumed memory (poisoned)`.

## [0.4.0] - 2026-12-19

### Added
- Per-run limits (ADR 0005), checked at every node start and before every model call and recorded on the step they stop:
  - deadline (`RUN_DEADLINE_SECONDS`);
  - model calls (`RUN_MAX_LLM_CALLS`);
  - tokens (`RUN_MAX_TOKENS`).
- Cancel a running or paused run, across processes: `POST /api/runs/{id}/cancel`, `memoryleak cancel`. Cancelled runs cannot be resumed.
- Crash recovery: a heartbeat on every executing run. On startup, runs left `running` by a dead process are marked failed (`OrphanedRun`), analysed, and can be resumed.
- Guardrails:
  - input guard: retrieved facts must look like facts and carry no prompt-injection text, otherwise they are kept out of the prompt and recorded (`guardrail_blocked`), and the analysis gate halts without a retry;
  - output guard: secrets are redacted from the model's summary (`guardrail_redacted`).
- New fault kind `prompt_injection`; the benchmark runs six fault kinds. New fixture `prompt_injection`.
- `FALLBACK_CHAT_MODEL` with a circuit breaker. Primary failures that the fallback recovered are not blamed by root cause (`metadata.recovered_by`).
- Model-server preflight before each run, also shown in `memoryleak doctor`: it names the missing model and the `ollama pull` command.
- Migration `0003` (`cancel_requested`, `heartbeat_at`); ADR 0005.

### Changed
- The Ollama setup writes `RUN_DEADLINE_SECONDS=3600` and `RUN_MAX_LLM_CALLS=12`.

## [0.3.0] - 2026-12-19

### Added
- Validated LangGraph workflow (ADR 0004):
  - a deterministic gate after Planner, Research and Analysis, with conditional edges;
  - one retry per step with the gate's problems as feedback (`AGENT_MAX_ATTEMPTS`);
  - a halt with `validation.halted_at` when attempts run out.
- Parallel research with `Send`: one worker per scooter (`AGENT_MAX_CONCURRENCY`). Tracing is safe in parallel: frame and span stacks are context variables, and provenance and merge rules use reducers.
- Steps and attempts are recorded on every event:
  - root cause skips superseded attempts and adds retry evidence;
  - scoring adds `step_attempts`, `gate_rejections`, `first_pass` and `memory_drift`;
  - the benchmark adds `first_pass_rate` and `mean_step_attempts`;
  - analytics merges node executions per agent (busy time).
- SQLite checkpointer (`$MEMORY_LEAK_HOME/checkpoints.db`):
  - human approval before the Validator: `require_approval`, `POST /api/runs/{id}/approve`, `memoryleak approve [--reject --note]`;
  - resume a crashed run from its last checkpoint: `POST /api/runs/{id}/resume`, `memoryleak resume`.
- Memory features modelled on Supermemory's docs and built locally:
  - Supermemory-style metadata filters;
  - a similarity `threshold` and `similarity` on results;
  - time-based forgetting (`expires_at`, `include_forgotten`);
  - an `updates` relation on new versions.
- New: sandbox-vs-baseline drift detection (`diverges_from_baseline`, a `memory_drift` warning).
- Migration `0002` (approval columns); `docs/design/agents-lld.md` now shows LangGraph's own drawing of the compiled graph.

### Changed
- A model reply that breaks the schema is retried by its step's gate instead of failing the run.
- Analysis searches only the facts saved in the same run (metadata filter).
- The `corrupt_state` and `wrong_output` faults now halt at the research or analysis gate, before a later step would crash or the Validator would run.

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
