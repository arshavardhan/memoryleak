"""A SEPARATE process that writes a run into the shared database (used by the WebSocket tests).

Usage: python writer_process.py <home> [poison]. Prints the run id, waits for a line on stdin,
then runs the workflow and stores the analysis, like the MCP server process would.
"""

from __future__ import annotations

import sys
from pathlib import Path

from agent_runtime import RuntimeDeps, run_workflow
from ml_testing import POISON, fake_container
from shared.models import FaultSpec

home = Path(sys.argv[1])
faults = [FaultSpec.model_validate(POISON)] if "poison" in sys.argv[2:] else []
c = fake_container(home)
run_id = c.runs.create(
    "demo", "Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?", faults, bool(faults)
)
print(run_id, flush=True)
sys.stdin.readline()
run_workflow(run_id, RuntimeDeps(c.runs, c.chat, c.memory, c.recorder))
c.run_service.analyze(run_id)
c.close()
print("done", flush=True)
