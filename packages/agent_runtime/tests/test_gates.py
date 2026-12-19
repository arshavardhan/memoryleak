"""The step gates' checks are pure functions over what the step had: tested directly."""

from __future__ import annotations

from typing import Any

from agent_runtime.gates import best_by_rule, check_plan, check_report, check_research, values_by_scooter

RETRIEVED = {
    "scooter:volta-x1:price_inr": "Volta X1 price_inr: 129999",
    "scooter:volta-x1:range_km": "Volta X1 range_km: 115",
    "scooter:volta-x1:top_speed_kmph": "Volta X1 top_speed_kmph: 80",
    "scooter:zippa-city:price_inr": "Zippa City price_inr: 99000",
    "scooter:zippa-city:range_km": "Zippa City range_km: 70",
    "scooter:kaveri-e2:price_inr": "Kaveri E2 price_inr: 164999",
    "scooter:kaveri-e2:range_km": "Kaveri E2 range_km: 140",
}


def report(rec: str = "volta-x1", **changes: Any) -> dict[str, Any]:
    claims = [{"fact_key": k, "value": v.rpartition(": ")[2]} for k, v in RETRIEVED.items()]
    return {"recommended_scooter": rec, "claims": claims, **changes}


def checks(problems: list[dict[str, Any]]) -> set[str]:
    return {p["check"] for p in problems}


def test_a_correct_report_passes() -> None:
    assert check_report(report(), RETRIEVED, 150000, None) == []


def test_selection_rule_uses_retrieved_values_only() -> None:
    values = values_by_scooter(RETRIEVED)
    assert best_by_rule(values, 150000) == "volta-x1"
    assert best_by_rule(values, 200000) == "kaveri-e2"
    assert best_by_rule(values, 50000) is None


def test_each_check_names_its_problem() -> None:
    assert "selection_rule" in checks(check_report(report("zippa-city"), RETRIEVED, 150000, None))
    assert "budget" in checks(check_report(report("kaveri-e2"), RETRIEVED, 150000, None))
    wrong = report()
    wrong["claims"][1] = {"fact_key": "scooter:volta-x1:range_km", "value": "40"}
    assert check_report(wrong, RETRIEVED, 150000, None) == [
        {"check": "grounding", "fact_key": "scooter:volta-x1:range_km", "expected": "115", "actual": "40"}
    ]
    missing = report()
    missing["claims"] = missing["claims"][1:]
    assert checks(check_report(missing, RETRIEVED, 150000, None)) == {"coverage"}
    detail = report()
    detail["claims"].append({"fact_key": "scooter:volta-x1:top_speed_kmph", "value": "80"})
    detail["claims"].append({"fact_key": "scooter:zippa-city:top_speed_kmph", "value": "60"})
    assert "consistency" in checks(check_report(detail, {**RETRIEVED, "scooter:zippa-city:top_speed_kmph":
                                                         "Zippa City top_speed_kmph: 60"}, 150000, None))  # fmt: skip
    assert checks(check_report(report("ghost"), RETRIEVED, 150000, None)) == {"decision"}
    assert check_report(None, RETRIEVED, 150000, "schema boom")[0]["actual"] == "schema boom"


def test_plan_and_research_checks() -> None:
    assert check_plan({"tasks": ["a", "b", "c"]}, None) == []
    assert checks(check_plan({"tasks": ["a", "a", ""]}, None)) == {"shape"}
    assert check_plan(None, "bad json")[0]["actual"] == "bad json"
    products = [{"slug": "volta-x1"}]
    assert check_research(products, [f"scooter:volta-x1:{f}" for f in
                          ("price_inr", "range_km", "top_speed_kmph", "charging_hours",
                           "service_centres_bengaluru")]) == []  # fmt: skip
    assert len(check_research(products, [])) == 5
    assert check_research([], [])[0]["fact_key"] == "products"
