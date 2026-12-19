"""Delete the demo project's runs, events and `sandbox-*` memory scopes; keep the `baseline` scope.

python scripts/reset_demo.py [project_id]
"""

from __future__ import annotations

import sys

from app_core import reset_demo
from shared import Settings

if __name__ == "__main__":
    counts = reset_demo(Settings(), sys.argv[1] if len(sys.argv) > 1 else None)
    print(", ".join(f"{k}: {v}" for k, v in counts.items()))
