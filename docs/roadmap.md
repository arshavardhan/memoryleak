# Roadmap (planned, not built)

AI agents section:
- What-if re-execution from a replay step (replay is recorded-only today).
- More fault kinds (e.g. latency, partial tool output) — each is one new `FaultHandler` class.
- Parallel LangGraph branches: the tracing stand-in assumes nodes run one at a time.
- Re-embedding/migrating `memory_vectors` when `EMBEDDING_MODEL` or dimensions change.
- Frameworks other than LangGraph; TypeScript SDK; OpenTelemetry ingest (contract: Won't).
