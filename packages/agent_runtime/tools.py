"""The Research agent's tool: a local lookup over the fictional dataset."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import observability
from agent_runtime.dataset import Dataset
from failure_injection import FaultPlan

SEARCH_PRODUCTS = "search_products"

SearchProducts = Callable[[str], list[dict[str, Any]]]


def make_search_products(plan: FaultPlan, dataset: Dataset, agent: str = "research") -> SearchProducts:
    """Build `search_products(query)` bound to this run's fault plan."""

    @observability.traced_tool(SEARCH_PRODUCTS)
    def search_products(query: str) -> list[dict[str, Any]]:
        plan.before_tool(agent, SEARCH_PRODUCTS)
        words = {w for w in query.lower().replace("-", " ").split() if w}
        named = [s for s in dataset.scooters if set(s.name.lower().split()) <= words]
        matches = named or dataset.scooters
        return [s.model_dump() | {"slug": s.slug} for s in matches]

    return search_products
