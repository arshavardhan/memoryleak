"""Scope rules: the one definition of `scope_key` and of what a valid scope/fact looks like."""

from __future__ import annotations

import json
import re
from typing import Any

from memory.errors import MemoryValidationError
from shared.models import Scope

_SCOPE_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_FACT_KEY = re.compile(r"^[a-z0-9][a-z0-9_:.\-]{0,199}$")
MAX_CONTENT_CHARS = 4000
MAX_QUERY_CHARS = 1000


def validate_scope(scope: Scope) -> Scope:
    if not _SCOPE_PART.match(scope.project_id):
        raise MemoryValidationError(f"invalid project_id {scope.project_id!r}")
    if scope.user_id is not None and not _SCOPE_PART.match(scope.user_id):
        raise MemoryValidationError(f"invalid user_id {scope.user_id!r}")
    return scope


def scope_key(scope: Scope) -> str:
    """`f"{project_id}:{user_id or ''}"` (contract section 7). Validates first."""
    validate_scope(scope)
    return f"{scope.project_id}:{scope.user_id or ''}"


def validate_fact(fact_key: str, content: str, metadata: dict[str, Any] | None) -> None:
    if not _FACT_KEY.match(fact_key):
        raise MemoryValidationError(f"invalid fact_key {fact_key!r}")
    if not content.strip():
        raise MemoryValidationError("fact content is empty")
    if len(content) > MAX_CONTENT_CHARS:
        raise MemoryValidationError(f"fact content exceeds {MAX_CONTENT_CHARS} characters")
    try:
        json.dumps(metadata or {})
    except (TypeError, ValueError) as exc:
        raise MemoryValidationError("fact metadata must be JSON-serialisable") from exc


def validate_query(query: str, limit: int) -> None:
    if not query.strip():
        raise MemoryValidationError("search query is empty")
    if len(query) > MAX_QUERY_CHARS:
        raise MemoryValidationError(f"search query exceeds {MAX_QUERY_CHARS} characters")
    if not 1 <= limit <= 50:
        raise MemoryValidationError("limit must be between 1 and 50")
