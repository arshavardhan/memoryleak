#!/usr/bin/env bash
# Runs the same checks as pre-commit/CI for the agents packages. Usage: tools/agents-dev/check.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONPATH="packages:stubs/backend:tests/support"
D=tools/agents-dev
echo "== ruff";          ruff check --config $D/ruff.toml packages tests scripts && ruff format --config $D/ruff.toml --check packages tests scripts
echo "== mypy --strict"; mypy --config-file $D/mypy.ini packages/failure_injection packages/agent_runtime packages/memory packages/causal_analysis packages/replay packages/analytics
echo "== import-linter"; lint-imports --config $D/importlinter.ini
echo "== pytest";        pytest -c $D/pytest.ini "$@"
