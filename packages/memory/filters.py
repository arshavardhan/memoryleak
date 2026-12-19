"""Typed metadata filter expressions for memory search (modelled on Supermemory's filter syntax).

A condition: {"field": "source", "operator": "eq", "value": "dataset"}
A group:     {"operator": "and" | "or", "operands": [condition | group, ...]}

Operators: eq, neq (string/number/bool) · gt, gte, lt, lte (numbers) · contains, notContains
(strings, optional "caseSensitive") · arrayContains, arrayNotContains (strings).
Limits: nesting depth 5, 200 operands per group, keys match [A-Za-z0-9_.-]+ and are literal
("a.b" is one key). Fields are read from the version's metadata, then from `fact_key`,
`created_by_agent` and `version`. On a list-valued field, eq matches if any item equals the value.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from memory.errors import MemoryValidationError
from shared.models import FactVersion

MAX_DEPTH = 5
MAX_OPERANDS = 200
_KEY = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_EQUALITY = {"eq", "neq"}
_NUMERIC = {"gt", "gte", "lt", "lte"}
_TEXT = {"contains", "notContains"}
_ARRAY = {"arrayContains", "arrayNotContains"}
_BUILTIN = ("fact_key", "created_by_agent", "version")

Filter = Mapping[str, Any]


def validate_filter(expr: Any, depth: int = 1) -> None:
    if not isinstance(expr, Mapping):
        raise MemoryValidationError("filter must be an object")
    if depth > MAX_DEPTH:
        raise MemoryValidationError(f"filter nesting deeper than {MAX_DEPTH} levels")
    op = expr.get("operator")
    if op in ("and", "or"):
        operands = expr.get("operands")
        if not isinstance(operands, list) or not operands:
            raise MemoryValidationError(f"'{op}' needs a non-empty 'operands' list")
        if len(operands) > MAX_OPERANDS:
            raise MemoryValidationError(f"at most {MAX_OPERANDS} operands per group")
        for operand in operands:
            validate_filter(operand, depth + 1)
        return
    field, value = expr.get("field"), expr.get("value")
    if not isinstance(field, str) or not _KEY.match(field):
        raise MemoryValidationError("filter field must match [A-Za-z0-9_.-]+")
    if op in _EQUALITY:
        if not isinstance(value, (str, int, float, bool)):
            raise MemoryValidationError(f"'{op}' takes a string, number or boolean")
    elif op in _NUMERIC:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise MemoryValidationError(f"'{op}' takes a JSON number")
    elif op in _TEXT | _ARRAY:
        if not isinstance(value, str):
            raise MemoryValidationError(f"'{op}' takes a string")
    else:
        raise MemoryValidationError(f"unknown filter operator {op!r}")


def _field(version: FactVersion, name: str) -> Any:
    if name in version.metadata:
        return version.metadata[name]
    if name in _BUILTIN:
        return getattr(version, name)
    return None


def matches(expr: Filter, version: FactVersion) -> bool:
    op = str(expr["operator"])
    if op == "and":
        return all(matches(o, version) for o in expr["operands"])
    if op == "or":
        return any(matches(o, version) for o in expr["operands"])
    actual = _field(version, expr["field"])
    value = expr["value"]
    items = actual if isinstance(actual, list) else [actual]
    if op == "eq":
        return any(bool(i == value) for i in items)
    if op == "neq":
        return all(bool(i != value) for i in items)
    if op in _NUMERIC:
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return False
        number = float(value)
        return {"gt": actual > number, "gte": actual >= number, "lt": actual < number, "lte": actual <= number}[op]
    if op in _TEXT:
        if not isinstance(actual, str):
            return op == "notContains"
        needle = str(value)
        hay, needle = (actual, needle) if expr.get("caseSensitive") else (actual.lower(), needle.lower())
        return (needle in hay) == (op == "contains")
    if op == "arrayContains":
        return isinstance(actual, list) and str(value) in actual
    return not (isinstance(actual, list) and str(value) in actual)  # arrayNotContains
