# MEMORY LEAK — the black box for AI agents

Records multi-agent LangGraph runs as linked events (a validated graph: a deterministic gate after
every step with one retry and feedback, parallel research, optional human approval, resume after a
crash, per-run limits and cancel, guardrails, a fallback model), traces facts through its own memory engine,
finds the earliest evidenced failure (confirmed or suspected) and everything it affected, replays
runs with no LLM calls, and injects controlled faults into sandbox runs. Local only: one SQLite
file, a dashboard on `127.0.0.1`, a CLI and an MCP server for Claude Code, Cursor and Codex.

## Quickstart (Python 3.11+, no Docker)

```bash
pip install -e .          # in a virtualenv
memoryleak init           # home (700), local token (600), database, migrations
memoryleak serve          # API + dashboard; prints http://127.0.0.1:8000/#token=…
```

Set `LLM_API_KEY` in `.env` first (see `.env.example`), or run fully offline with Ollama:
`install.cmd` (double-click) or `scripts\setup_ollama.ps1` on Windows or `bash scripts/setup_ollama.sh` on macOS/Linux (pinned
versions and every setting: [docs/ollama.md](docs/ollama.md)). Then run the demo from another terminal, or from the dashboard:

```bash
memoryleak run-demo                                  # healthy run
memoryleak run-demo --fault memory_poison:research   # sandbox run; prints the root cause
memoryleak run-demo --require-approval               # pauses before the validator
memoryleak approve <run_id>                          # or: --reject --note "why"
memoryleak resume latest                             # continue a crashed run from its checkpoint
memoryleak cancel <run_id>                           # stop a running or paused run
memoryleak score latest                              # 0-100 scorecard for the last run
memoryleak eval                                      # benchmark: 5 healthy + every fault, pass/fail
memoryleak doctor                                    # checks and fixes
claude mcp add memory-leak -- memoryleak mcp         # ask "why did the last run fail?"
```

The dashboard is the frontend builder's `apps/web` (`cd apps/web && npm ci && npm run build`);
until it is built, `/` shows a short notice and the API reference is at `/api/docs`.

## Docs

[Contract](docs/contracts.md) · [HLD](docs/design/hld.md) · [LLD](docs/design/lld.md) ·
[Agents design](docs/design/agents-lld.md) · [Evaluation](docs/evaluation.md) · [ADRs](docs/adr) · [REST/WebSocket API](docs/api.md) · [MCP](docs/mcp.md) · [Ollama](docs/ollama.md) ·
[AI agents section](docs/agents/README.md) · [Demo script](docs/agents/demo-script.md) ·
[Roadmap](docs/roadmap.md)

## Development

```bash
pip install -r requirements.lock && pip install --no-deps -e .
pre-commit install            # ruff, mypy --strict, import-linter, pytest (+ frontend hooks)
pytest                        # unit, integration-per-boundary and e2e; never calls an LLM
pytest -m integration         # real provider checks (needs a key)
python scripts/reset_demo.py  # delete demo runs and sandbox memory, keep the baseline scope
```
