from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from failure_injection.handlers import FaultHandler, handler_for
from shared.models import FaultKind, FaultSpec


class FaultPlan:
    """The faults for one run. Each hook chains the handlers that target `agent`.

    An empty plan returns every input unchanged and records nothing.
    """

    def __init__(self, handlers: Iterable[FaultHandler] = ()) -> None:
        self._handlers = list(handlers)

    @classmethod
    def from_specs(
        cls,
        specs: Iterable[FaultSpec],
        defaults: Mapping[FaultKind, Mapping[str, Any]] | None = None,
    ) -> FaultPlan:
        """Build a plan. `defaults` lets the runtime supply per-kind default params
        (e.g. which fact `memory_poison` targets); explicit spec params win."""
        handlers = []
        for spec in specs:
            base = dict((defaults or {}).get(spec.kind, {}))
            merged = spec.model_copy(update={"params": {**base, **spec.params}})
            handlers.append(handler_for(merged))
        return cls(handlers)

    @property
    def is_empty(self) -> bool:
        return not self._handlers

    def _for(self, agent: str) -> list[FaultHandler]:
        return [h for h in self._handlers if h.applies_to(agent)]

    def before_tool(self, agent: str, tool_name: str) -> None:
        for h in self._for(agent):
            h.before_tool(tool_name)

    def transform_output(self, agent: str, output: dict[str, Any]) -> dict[str, Any]:
        for h in self._for(agent):
            output = h.transform_output(output)
        return output

    def transform_state(self, agent: str, update: dict[str, Any]) -> dict[str, Any]:
        for h in self._for(agent):
            update = h.transform_state(update)
        return update

    def transform_memory_fact(self, agent: str, fact_key: str, content: str) -> str:
        for h in self._for(agent):
            content = h.transform_memory_fact(fact_key, content)
        return content

    def force_validation_failure(self, agent: str) -> bool:
        forced = False
        for h in self._for(agent):
            forced = h.force_validation_failure() or forced
        return forced
