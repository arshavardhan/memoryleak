"""The demo's local, fictional product dataset and the one definition of fact keys/content."""

from __future__ import annotations

import json
import re
from functools import cache
from importlib import resources
from typing import Any

from pydantic import BaseModel

FACT_FIELDS: tuple[str, ...] = (
    "price_inr",
    "range_km",
    "top_speed_kmph",
    "charging_hours",
    "service_centres_bengaluru",
)
COMPARISON_FIELDS: tuple[str, ...] = ("price_inr", "range_km")
DETAIL_FIELDS: tuple[str, ...] = tuple(f for f in FACT_FIELDS if f not in COMPARISON_FIELDS)

_LAKH = re.compile(r"₹\s*([\d.]+)\s*lakh", re.IGNORECASE)


class Scooter(BaseModel):
    name: str
    price_inr: int
    range_km: int
    top_speed_kmph: int
    charging_hours: float
    service_centres_bengaluru: int
    source: str

    @property
    def slug(self) -> str:
        return slugify(self.name)

    def value(self, field: str) -> str:
        return format_value(getattr(self, field))


class Dataset(BaseModel):
    dataset: str
    version: str
    notice: str
    default_task: str
    default_budget_inr: int
    selection_rule: str
    scooters: list[Scooter]

    def by_slug(self) -> dict[str, Scooter]:
        return {s.slug: s for s in self.scooters}

    def budget_for(self, task: str) -> int:
        match = _LAKH.search(task)
        return round(float(match.group(1)) * 100_000) if match else self.default_budget_inr

    def right_answer(self, budget: int) -> Scooter | None:
        """`selection_rule`, in code: within budget, longest range, then most service centres."""
        within = [s for s in self.scooters if s.price_inr <= budget]
        if not within:
            return None
        return max(within, key=lambda s: (s.range_km, s.service_centres_bengaluru))


@cache
def load_dataset() -> Dataset:
    raw = resources.files("agent_runtime").joinpath("data/scooters.json").read_text(encoding="utf-8")
    return Dataset.model_validate(json.loads(raw))


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def format_value(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def fact_key(slug: str, field: str) -> str:
    return f"scooter:{slug}:{field}"


def parse_fact_key(key: str) -> tuple[str, str] | None:
    parts = key.split(":")
    if len(parts) != 3 or parts[0] != "scooter":
        return None
    return parts[1], parts[2]


def fact_content(name: str, field: str, value: str) -> str:
    return f"{name} {field}: {value}"


def fact_value(content: str) -> str:
    """The value part of a fact's content: everything after the last ': '."""
    return content.rpartition(": ")[2]
