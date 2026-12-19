# Roadmap (planned, not built)

- What-if re-execution from a replay step (replay is recorded-only by design today; the checkpointer
  added in 0.3 keeps every step's state, which is the starting point for this).
- Dashboard controls for approve/reject and resume (the API exists since 0.3; frontend builder).
- More fault kinds (latency, partial tool output): each is one new `FaultHandler` class.
- Re-embedding when `EMBEDDING_MODEL`/`EMBEDDING_DIMENSIONS` change (today: a fresh database).
- SDK auto-configuration for users' own apps (`memoryleak.connect()` creating runs and the DB recorder).
- Generated TypeScript types from `/api/openapi.json` in `apps/web` (frontend builder).
- Won't (contract): cloud hosting, accounts, teams, billing, TypeScript SDK, OpenTelemetry ingest, frameworks other than LangGraph.
