"""Pydantic schemas for model outputs (one source; the prompts reference these fields)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tasks: list[str] = Field(min_length=3, max_length=3, description="Exactly three research tasks")


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_key: str = Field(description="A fact_key exactly as given in the retrieved facts")
    value: str = Field(description="The text after the last ': ' in that fact's content, copied exactly")


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommended_scooter: str = Field(description="Slug of the recommended scooter, e.g. 'volta-x1'")
    summary: str = Field(max_length=1200)
    claims: list[Claim] = Field(min_length=1)
