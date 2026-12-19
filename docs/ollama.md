# Running MEMORY LEAK on a local Ollama

Fully offline: no API key, no cloud. One command.

**Windows, one click:** double-click `install.cmd` in the project folder (uses `qwen2.5:3b`,
about 2.2 GB of downloads, suited to CPU-only laptops), then `start.cmd` to run the API.

**Windows** (PowerShell, from the repo folder):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_ollama.ps1
powershell -ExecutionPolicy Bypass -File scripts\setup_ollama.ps1 -ChatModel qwen2.5:3b   # 8 GB RAM or no GPU
```

If Ollama is already installed, the script keeps your version and says so; add
`-InstallPinnedOllama` to install 0.40.21.

**macOS/Linux:**

```bash
bash scripts/setup_ollama.sh                          # 16 GB RAM, Apple Silicon or a GPU
CHAT_MODEL=qwen2.5:3b bash scripts/setup_ollama.sh    # 8 GB RAM or CPU-only
```

It installs Ollama, pulls the models, checks both endpoints, writes `.env`, installs the
locked Python dependencies into `.venv`, runs `memoryleak init` and `doctor` and two demo runs.
It finishes with `memoryleak eval`, which scores 3 healthy runs and one run of each fault kind and
exits 1 if any threshold is missed (see [evaluation.md](evaluation.md)).

## Pinned versions

| Part | Version | Why |
| --- | --- | --- |
| Ollama | **0.40.21** (stable, 4 Dec 2026) | OpenAI-compatible `/v1/chat/completions` (JSON mode) and `/v1/embeddings` |
| Chat model | **`qwen2.5:7b`** (about 4.7 GB) | Reliable JSON-mode output, no "thinking" block mixed into replies, follows "copy values exactly" |
| Small chat model | **`qwen2.5:3b`** (about 1.9 GB) | For 8 GB machines; less accurate recommendations, same pipeline |
| Embeddings | **`nomic-embed-text:v1.5`** (274 MB, **768** dims) | Most-used Ollama embedder, runs on CPU, 8K context |
| Python | 3.11+ | dependencies from `requirements.lock` |

Thinking models (e.g. `qwen3`) are not recommended here: the adapter sends plain JSON-mode
requests and expects only JSON back.

## Every setting, filled in (`.env`)

Copy `.env.ollama.example` to `.env` (the script does this):

| Setting | Value | Note |
| --- | --- | --- |
| `MEMORY_LEAK_HOME` | `~/.memoryleak-ollama` | separate from an OpenAI database (different vector size) |
| `DATABASE_PATH` | *(default)* `$MEMORY_LEAK_HOME/memoryleak.db` | |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | |
| `LLM_API_KEY` | `ollama` | ignored by Ollama, but the client needs a value |
| `CHAT_MODEL` | `qwen2.5:7b` (or `qwen2.5:3b`) | |
| `EMBEDDING_MODEL` | `nomic-embed-text:v1.5` | |
| `EMBEDDING_DIMENSIONS` | `768` | must match the model **before** `memoryleak init` |
| `MEMORY_BACKEND` | `sqlite` | |
| `API_HOST` | `127.0.0.1` | anything else is refused |
| `API_PORT` | `8000` | |
| `DEFAULT_PROJECT_ID` | `demo` | |
| `MAX_PAYLOAD_CHARS` | `20000` | |
| `LLM_TIMEOUT_SECONDS` | `300` | per call; local models on CPU are slow |
| `RUN_DEADLINE_SECONDS` | `3600` | the whole run is stopped (and recorded) after this |
| `RUN_MAX_LLM_CALLS` | `12` | a normal run uses 2; retries use more |
| `FALLBACK_CHAT_MODEL` | *(optional)* `qwen2.5:3b` | used when `CHAT_MODEL` fails or is not pulled |

The local token is not a setting: `memoryleak init` creates it, `memoryleak serve` prints a link with it.

## Optional: cost shows $0 instead of "Unavailable"

Local inference has no per-token price. To record that (it is a fact, not a guess), add to
`pricing.yaml`, then run `memoryleak init` again:

```yaml
models:
  qwen2.5:7b:
    input_usd_per_1m: 0
    output_usd_per_1m: 0
    version: local-ollama-0.40.21
    effective_date: "2026-12-19"
    source_url: http://localhost:11434
```

## MCP with Ollama settings

Claude Code starts `memoryleak mcp` from your project folder, where `.env` is found. Tools that
start it elsewhere need the settings passed in. Use the venv's absolute path:

```bash
claude mcp add memory-leak -- /ABS/PATH/memory-leak/.venv/bin/memoryleak mcp
```

`.cursor/mcp.json`:

```json
{ "mcpServers": { "memory-leak": {
  "command": "/ABS/PATH/memory-leak/.venv/bin/memoryleak", "args": ["mcp"],
  "env": { "MEMORY_LEAK_HOME": "~/.memoryleak-ollama", "LLM_BASE_URL": "http://localhost:11434/v1",
           "LLM_API_KEY": "ollama", "CHAT_MODEL": "qwen2.5:7b",
           "EMBEDDING_MODEL": "nomic-embed-text:v1.5", "EMBEDDING_DIMENSIONS": "768" } } } }
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.memory-leak]
command = "/ABS/PATH/memory-leak/.venv/bin/memoryleak"
args = ["mcp"]
env = { MEMORY_LEAK_HOME = "~/.memoryleak-ollama", LLM_BASE_URL = "http://localhost:11434/v1", LLM_API_KEY = "ollama", CHAT_MODEL = "qwen2.5:7b", EMBEDDING_MODEL = "nomic-embed-text:v1.5", EMBEDDING_DIMENSIONS = "768" }
```

## Manual steps (if you prefer)

1. Install Ollama 0.40.21 from <https://github.com/ollama/ollama/releases/tag/v0.40.21>
   (`OllamaSetup.exe` on Windows; on Linux:
   `curl -fsSL https://ollama.com/install.sh | OLLAMA_VERSION=0.40.21 sh`). Check: `ollama -v`.
2. `ollama pull qwen2.5:7b` and `ollama pull nomic-embed-text:v1.5`.
3. Copy `.env.ollama.example` to `.env`.
4. Python 3.11+ virtualenv:
   - macOS/Linux: `python3 -m venv .venv && . .venv/bin/activate`
   - Windows: `py -3.11 -m venv .venv` then `.venv\Scripts\activate`
5. `pip install -r requirements.lock` then `pip install --no-deps -e .`
6. `memoryleak init`, `memoryleak doctor`, `memoryleak run-demo --fault memory_poison:research`,
   then `memoryleak serve`.

## Known limits

- **Speed on CPU:** each model call gets `LLM_TIMEOUT_SECONDS` (300 here) and 3 attempts. If
  `memoryleak eval` shows timeouts, use `qwen2.5:3b` or raise the timeout.
- **Answer quality:** small local models may pick a different scooter than GPT-class models. The
  Validator still checks every claim against the dataset, and `memory_poison` is still caught,
  because Analysis must quote price and range for every scooter.
- **Switching providers:** OpenAI uses 1536-dimension vectors and this setup uses 768, so each
  needs its own `MEMORY_LEAK_HOME`.
