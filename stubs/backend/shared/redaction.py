"""DEV-ONLY STAND-IN for the backend's `shared.redact` (contract section 10)."""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEY = re.compile(r"api_key|authorization|password|secret|token|cookie", re.IGNORECASE)
REDACTED = "[REDACTED]"


def redact(value: Any, max_chars: int = 20000) -> Any:
    if isinstance(value, dict):
        return {
            k: (REDACTED if isinstance(k, str) and _SECRET_KEY.search(k) else redact(v, max_chars))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v, max_chars) for v in value]
    if isinstance(value, str) and len(value) > max_chars:
        return value[:max_chars] + "…[truncated]"
    return value
