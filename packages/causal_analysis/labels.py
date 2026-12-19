"""Short, specific human labels for events (shared by root-cause evidence and the graph)."""

from __future__ import annotations

from typing import Any

from shared.models import Event, EventType


def _get(payload: dict[str, Any] | None, key: str) -> Any:
    return (payload or {}).get(key)


def value_part(value: Any, limit: int = 60) -> str:
    """'Volta X1 range_km: 115' → '115'; lists → '[n items]'; None → 'nothing'; long text truncated."""
    if value is None:
        return "nothing"
    if isinstance(value, (list, tuple)):
        return f"[{len(value)} items]"
    if isinstance(value, dict):
        return f"{{{len(value)} fields}}"
    s = str(value)
    s = s.rpartition(": ")[2] if ": " in s else s
    return s if len(s) <= limit else s[: limit - 1] + "…"


def label(e: Event) -> str:
    t = e.event_type
    if t in (EventType.AGENT_STARTED, EventType.AGENT_COMPLETED):
        name = e.node_name or e.agent_name or "agent"
        product = _get(_get(e.input_payload, "state"), "product")
        if isinstance(product, dict) and product.get("slug"):
            name = f"{name} {product['slug']}"
        attempt = e.metadata.get("attempt")
        return f"{name} (attempt {attempt})" if isinstance(attempt, int) and attempt > 1 else name
    if t is EventType.MEMORY_SAVE:
        key = _get(e.output_payload, "fact_key") or _get(e.input_payload, "fact_key") or "fact"
        version = _get(e.output_payload, "version")
        return f"{key} v{version}" if version is not None else str(key)
    if t is EventType.MEMORY_SEARCH:
        return f"search '{_get(e.input_payload, 'query') or ''}'"
    if t is EventType.TOOL_CALL:
        return e.tool_name or "tool"
    if t is EventType.LLM_CALL:
        return f"llm {e.model_name or 'call'}"
    if t is EventType.VALIDATION_RESULT:
        return f"validation {_get(e.output_payload, 'verdict') or e.status.value}"
    if t is EventType.INJECTED_FAULT:
        return f"fault {_get(e.output_payload, 'kind') or _get(e.input_payload, 'kind') or ''}".strip()
    if t is EventType.STATE_UPDATE:
        return f"{e.agent_name or 'agent'} state update"
    if t is EventType.ERROR:
        return e.error_type or "error"
    return str(t.value)


def describe(e: Event) -> str:
    return f"{e.event_type.value} {label(e)}"
