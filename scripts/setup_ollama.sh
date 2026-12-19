#!/usr/bin/env bash
# Set up MEMORY LEAK on a local Ollama with pinned versions, then prove it works end to end.
#
#   bash scripts/setup_ollama.sh            # default chat model qwen2.5:7b
#   CHAT_MODEL=qwen2.5:3b bash scripts/setup_ollama.sh   # 8 GB RAM / CPU-only machines
#
# Steps: Ollama 0.40.21 → models → check embedding size → .env → venv + locked install →
#        memoryleak init → doctor → demo runs → `memoryleak eval` (scored validation).
set -euo pipefail

OLLAMA_VERSION="${OLLAMA_VERSION:-0.40.21}"
CHAT_MODEL="${CHAT_MODEL:-qwen2.5:7b}"
EMBEDDING_MODEL="${EMBEDDING_MODEL:-nomic-embed-text:v1.5}"
EMBEDDING_DIMENSIONS="${EMBEDDING_DIMENSIONS:-768}"
OLLAMA_URL="http://localhost:11434"

cd "$(dirname "$0")/.."
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
die() { printf '\033[31merror: %s\033[0m\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------------- 1. Ollama
say "1. Ollama $OLLAMA_VERSION"
have="$(ollama -v 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | tail -1 || true)"
if [ "$have" = "$OLLAMA_VERSION" ]; then
  echo "Ollama $have already installed"
else
  case "$(uname -s)" in
    Linux)
      echo "Installing Ollama $OLLAMA_VERSION (found: ${have:-none})"
      curl -fsSL https://ollama.com/install.sh | OLLAMA_VERSION="$OLLAMA_VERSION" sh ;;
    Darwin)
      die "install Ollama $OLLAMA_VERSION for macOS from https://github.com/ollama/ollama/releases/tag/v$OLLAMA_VERSION, open it once, then re-run (found: ${have:-none})" ;;
    *)
      die "on Windows install OllamaSetup.exe from https://github.com/ollama/ollama/releases/tag/v$OLLAMA_VERSION and follow docs/ollama.md" ;;
  esac
fi

if ! curl -fs "$OLLAMA_URL/api/version" >/dev/null; then
  echo "Starting the Ollama server"
  (ollama serve >"${TMPDIR:-/tmp}/ollama-serve.log" 2>&1 &)
  for _ in $(seq 1 30); do curl -fs "$OLLAMA_URL/api/version" >/dev/null && break; sleep 1; done
fi
curl -fs "$OLLAMA_URL/api/version" || die "Ollama server is not answering on $OLLAMA_URL"
echo

# ---------------------------------------------------------------------------- 2. models
say "2. Models: $CHAT_MODEL (chat), $EMBEDDING_MODEL (embeddings)"
ollama pull "$CHAT_MODEL"
ollama pull "$EMBEDDING_MODEL"

# ---------------------------------------------------- 3. check both through the /v1 API we use
say "3. Checking the OpenAI-compatible endpoints"
dims="$(curl -fs "$OLLAMA_URL/v1/embeddings" -H 'Content-Type: application/json' \
  -d "{\"model\":\"$EMBEDDING_MODEL\",\"input\":\"Volta X1 range_km: 115\"}" \
  | python3 -c 'import sys,json; print(len(json.load(sys.stdin)["data"][0]["embedding"]))')"
[ "$dims" = "$EMBEDDING_DIMENSIONS" ] || die "$EMBEDDING_MODEL returned $dims dimensions; set EMBEDDING_DIMENSIONS=$dims"
echo "embeddings: $dims dimensions"
curl -fs "$OLLAMA_URL/v1/chat/completions" -H 'Content-Type: application/json' -d "{
  \"model\":\"$CHAT_MODEL\",\"temperature\":0,\"response_format\":{\"type\":\"json_object\"},
  \"messages\":[{\"role\":\"user\",\"content\":\"Reply with the JSON object {\\\"ok\\\": true}\"}]}" \
  | python3 -c 'import sys,json; r=json.load(sys.stdin); json.loads(r["choices"][0]["message"]["content"]); print("chat JSON mode: ok, usage:", r.get("usage"))'

# ---------------------------------------------------------------------------- 4. .env
say "4. .env"
if [ -f .env ]; then
  cp .env ".env.backup.$(date +%Y%m%d%H%M%S)"
  echo "Existing .env backed up"
fi
sed -e "s|^CHAT_MODEL=.*|CHAT_MODEL=$CHAT_MODEL|" \
    -e "s|^EMBEDDING_MODEL=.*|EMBEDDING_MODEL=$EMBEDDING_MODEL|" \
    -e "s|^EMBEDDING_DIMENSIONS=.*|EMBEDDING_DIMENSIONS=$EMBEDDING_DIMENSIONS|" \
    .env.ollama.example > .env
grep -E '^(MEMORY_LEAK_HOME|LLM_BASE_URL|CHAT_MODEL|EMBEDDING_MODEL|EMBEDDING_DIMENSIONS)=' .env

# -------------------------------------------------------- 5. Python env, locked install
say "5. Python virtualenv and locked install"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || die "Python 3.11+ is required"
[ -d .venv ] || python3 -m venv .venv
# shellcheck disable=SC1091
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.lock
pip install -q --no-deps -e .

# ------------------------------------------------------------- 6. init, doctor, demo runs
say "6. memoryleak init + doctor"
memoryleak init
memoryleak doctor || echo "(the dashboard check stays FIX until apps/web is built)"

say "7. Demo: a healthy run, then a memory_poison sandbox run"
memoryleak run-demo
memoryleak run-demo --fault memory_poison:research

say "8. Validation: 3 healthy runs + every fault kind, scored (exit 1 if any threshold is missed)"
memoryleak eval --healthy 3 --fault-repeats 1 --json "eval-$CHAT_MODEL.json"

say "Done. Start the dashboard/API with:  . .venv/bin/activate && memoryleak serve"
echo "MCP (Claude Code):  claude mcp add memory-leak -- $(pwd)/.venv/bin/memoryleak mcp"
