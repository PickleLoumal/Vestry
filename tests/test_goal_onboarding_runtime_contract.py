from vestry.orchestrator.onboarding_runtime import _PROFILE_GOALS_DRAFT_SCHEMA


def test_onboarding_goal_schema_uses_canonical_goal_wire_contract() -> None:
    goal = _PROFILE_GOALS_DRAFT_SCHEMA["properties"]["goals"]["items"]
    priority = goal["properties"]["priority"]
    factor = goal["properties"]["factors"]["items"]["properties"]

    assert priority["enum"] == ["none", "urgent", "high", "medium", "low"]
    assert "survival_runway_months" in factor["metric_key"]["enum"]
    assert factor["healthy_boundary"]["type"] == "string"
    assert factor["critical_boundary"]["type"] == "string"
    assert "pattern" in factor["healthy_boundary"]
    assert "pattern" in factor["critical_boundary"]
