# ADR 0001: A local modular monolith on one SQLite file, reachable over MCP

- Status: accepted
- Date: 2026-12-19
- Author: backend builder

## Context

MEMORY LEAK records multi-agent runs on a developer's machine and must be usable from inside AI
coding tools. We have 24 hours and three builders. The core loop (record → detect → explain →
replay → ask through MCP) has to work offline, start in seconds and hold sensitive agent payloads.

## Decision

1. **One Python project, layered packages, one composition root.** Every package under `packages/`
   is importable by name; `import-linter` enforces the LLD layers. REST, MCP and the CLI are thin
   adapters over `app_core.build_container(settings)`.
2. **One SQLite file** (`$MEMORY_LEAK_HOME/memoryleak.db`, WAL) holds runs, events, dependencies,
   pricing and the memory engine (sqlite-vec for vectors, FTS5 for keywords). Each entry point
   (`serve`, `mcp`) is its own process on the same file. Event appends use `BEGIN IMMEDIATE`, so
   sequences stay unique across processes; the dashboard sees MCP-started runs by tailing the table
   every 300 ms (no cross-process callbacks).
3. **No Docker, no servers to install.** `pip install -e .`, `memoryleak init`, `memoryleak serve`.
   Nothing listens beyond `127.0.0.1`; a local token guards REST and WebSocket.
4. **An MCP server over stdio** (official Python SDK) is the "inside your tools" surface: Claude
   Code, Cursor and Codex start `memoryleak mcp` themselves; no port, no token, no network.

## Consequences

- Zero-ops local install and one file to back up or delete; data never leaves the machine except
  calls to the configured LLM endpoint.
- SQLite serialises writers. That is fine for one developer's runs (tens of events per second);
  it is not a multi-user server. Cloud hosting and teams stay on the roadmap.
- The vec0 table has a fixed embedding dimension: changing `EMBEDDING_DIMENSIONS` needs a new
  database (documented in `.env.example`).
- Two processes may run agent workflows at once; each has its own bounded worker pool (2).
