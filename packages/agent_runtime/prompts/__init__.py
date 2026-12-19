"""One loader for agent prompts (prompt text lives only in prompts/*.md)."""

from __future__ import annotations

from functools import cache
from importlib import resources


@cache
def load_prompt(agent: str) -> str:
    return resources.files("agent_runtime.prompts").joinpath(f"{agent}.md").read_text(encoding="utf-8").strip()
