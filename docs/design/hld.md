# High-level design (HLD)

```text
 Developer's machine (everything below runs locally; nothing listens beyond 127.0.0.1)
 ┌──────────────────────────────────────────────────────────────────────────────────────┐
 │                                                                                      │
 │  Agent app (LangGraph)          AI coding tools                Browser               │
 │  + memoryleak SDK               Claude Code / Cursor / Codex   localhost dashboard   │
 │        │ (in-process)                  │ MCP over stdio              │ REST + WS     │
 │        ▼                               ▼                             ▼               │
 │  ┌───────────────┐            ┌─────────────────┐           ┌──────────────────┐     │
 │  │ Observability │            │   MCP adapter   │           │   API adapter    │     │
 │  │ (SDK: record) │            │ (mcp_server)    │           │ (FastAPI + WS)   │     │
 │  └──────┬────────┘            └────────┬────────┘           └────────┬─────────┘     │
 │         │                              └──────────────┬──────────────┘   CLI adapter │
 │         │                                             ▼                  (memoryleak)│
 │         │                          ┌────────────────────────────────────┐     │      │
 │         │                          │ Application core (app_core)        │◄────┘      │
 │         │                          │ RunService · QueryService ·        │            │
 │         │                          │ MemoryQueryService · Container     │            │
 │         │                          └───────┬───────────────┬────────────┘            │
 │         ▼                                  ▼               ▼                         │
 │  ┌──────────────┐   ┌──────────────────────────┐   ┌──────────────────────────────┐  │
 │  │ Event store  │   │ Agent runtime + Memory   │   │ Analysis (pure functions)    │  │
 │  │ (repos)      │   │ engine + Fault injection │   │ root cause · graph · replay  │  │
 │  └──────┬───────┘   └──────┬────────────┬──────┘   │ · analytics                  │  │
 │         │                  │            │          └──────────────────────────────┘  │
 │         ▼                  ▼            ▼                                            │
 │  ┌──────────────────────────────┐   ┌────────────────────────────────────┐           │
 │  │ SQLite file (~/.memoryleak/) │   │ LLM provider port                  │───────────┼──► OpenAI API, or a local
 │  │ WAL · FTS5 · sqlite-vec      │   │ chat + embeddings (OpenAI-compat.) │           │    Ollama via base URL
 │  └──────────────────────────────┘   └────────────────────────────────────┘           │
 └──────────────────────────────────────────────────────────────────────────────────────┘
```

- **One process per entry point, one shared database file.** `memoryleak serve` runs the API, WebSocket and the built dashboard on `127.0.0.1:8000`. `memoryleak mcp` runs the MCP server over stdio (started by the AI tool). Both open the same SQLite file in WAL mode, so a run started from MCP shows up live in the dashboard.
- **Live updates by tailing the database**, not by in-process callbacks: the WebSocket handler reads new events for its run every 300 ms with `after_sequence`. This works across processes and keeps the recorder simple.
- **LLM provider is swappable:** any OpenAI-compatible endpoint (`LLM_BASE_URL`), so the whole stack can run fully offline with Ollama.

