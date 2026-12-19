# Changelog (AI agents section) — fold into CHANGELOG.md at release

## Unreleased (agents/core)
- feat(failure_injection): FaultPlan with registered handlers for all five fault kinds
- feat(agent_runtime): fictional scooter dataset, traced `search_products`, OpenAI-compatible ChatModel, prompts
- feat(memory): scoped versioned memory engine (SQLite sqlite-vec + FTS5, in-memory fallback), RRF hybrid search, activity rows
- feat(agent_runtime): four-agent LangGraph workflow and `run_workflow`
- feat(causal_analysis): `analyze_run` and `build_graph`
- feat(replay): recorded replay; feat(analytics): per-agent metrics and cost
- test: shared fixture runs for the frontend; e2e memory-poisoning test
- docs: integration notes, ADR 0001, demo script
