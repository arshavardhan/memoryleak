from __future__ import annotations

from agent_runtime.dataset import fact_content, fact_key, fact_value, load_dataset, parse_fact_key
from agent_runtime.prompts import load_prompt
from agent_runtime.schemas import Recommendation
from agent_runtime.tools import make_search_products
from failure_injection import FaultPlan
from ml_testing import in_agent, traced_run
from shared.models import EventType


def test_dataset_has_four_fictional_scooters_and_one_right_answer() -> None:
    data = load_dataset()
    assert [s.name for s in data.scooters] == ["Volta X1", "Zippa City", "Kaveri E2", "Ampro Lite"]
    assert all(s.source.startswith("fictional-dataset:") for s in data.scooters)
    budget = data.budget_for(data.default_task)
    assert budget == 150_000
    within = [s for s in data.scooters if s.price_inr <= budget]
    best = data.right_answer(budget)
    assert best.slug == "volta-x1"
    assert all(best.range_km > s.range_km for s in within if s is not best)
    assert any(s.price_inr > budget and s.range_km > best.range_km for s in data.scooters)  # a tempting wrong answer


def test_budget_parsing() -> None:
    data = load_dataset()
    assert data.budget_for("under ₹1.2 lakh please") == 120_000
    assert data.budget_for("no budget given") == data.default_budget_inr


def test_fact_key_and_content_round_trip() -> None:
    key = fact_key("volta-x1", "range_km")
    assert key == "scooter:volta-x1:range_km"
    assert parse_fact_key(key) == ("volta-x1", "range_km")
    assert parse_fact_key("other:thing") is None
    content = fact_content("Volta X1", "charging_hours", "6.5")
    assert content == "Volta X1 charging_hours: 6.5" and fact_value(content) == "6.5"
    assert load_dataset().by_slug()["volta-x1"].value("charging_hours") == "5"


def test_search_products_is_traced_and_matches_names() -> None:
    tool = make_search_products(FaultPlan(), load_dataset())
    with traced_run() as run:
        out = in_agent("research", lambda: {"r": tool("Volta X1 review")})["r"]
        assert [p["slug"] for p in out] == ["volta-x1"]
        (call,) = run.events(EventType.TOOL_CALL)
        assert call.tool_name == "search_products" and call.agent_name == "research"
        assert call.output_payload is not None and call.output_payload["result"][0]["name"] == "Volta X1"
    assert len(tool("which scooter should I buy")) == 4


def test_prompts_load_from_files_and_mention_schema_fields() -> None:
    analysis = load_prompt("analysis")
    for field in Recommendation.model_fields:
        assert field in analysis
    assert "exactly three" in load_prompt("planner")
