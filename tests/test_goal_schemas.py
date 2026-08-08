from datetime import date

import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.goals import GoalCreateRequest


def factor(
    metric_key: str = "liquidity_coverage_months",
    *,
    role: str = "primary",
) -> dict:
    return {
        "metric_key": metric_key,
        "scope": {"type": "ledger"},
        "window": {"kind": "trailing_months", "months": 3},
        "presentation_role": role,
        "health_effect": "required",
        "direction": "at_least",
        "healthy_boundary": "6",
        "critical_boundary": "4",
    }


def definition(**overrides) -> dict:
    value = {
        "title": "Emergency resilience",
        "purpose": "Keep household liquidity resilient.",
        "importance": "standard",
        "effective_from": date(2026, 8, 7).isoformat(),
        "factors": [factor()],
    }
    value.update(overrides)
    return value


def create_request_payload(**overrides) -> dict:
    payload = {
        "idempotency_key": "goal-test-create-0001",
        "definition": definition(),
    }
    payload.update(overrides)
    return payload


def test_goal_create_is_always_draft_and_accepts_no_lifecycle_input() -> None:
    request = GoalCreateRequest.model_validate(create_request_payload())
    assert "lifecycle_state" not in type(request).model_fields
    assert request.definition.importance.value == "standard"
    assert request.definition.factors[0].healthy_boundary == 6

    with pytest.raises(ValidationError, match="lifecycle_state"):
        GoalCreateRequest.model_validate(
            create_request_payload(lifecycle_state="active")
        )


def test_factor_goal_requires_exactly_one_primary() -> None:
    with pytest.raises(ValidationError, match="exactly one enabled primary"):
        GoalCreateRequest.model_validate(
            create_request_payload(
                definition=definition(factors=[factor(role="supporting")]),
            )
        )


def test_definition_rejects_duplicate_factor_window() -> None:
    with pytest.raises(ValidationError, match="cannot repeat"):
        GoalCreateRequest.model_validate(
            create_request_payload(
                definition=definition(
                    factors=[factor(), factor(role="supporting")]
                ),
            )
        )


def test_funding_only_definition_is_valid_and_does_not_invent_health() -> None:
    request = GoalCreateRequest.model_validate(
        create_request_payload(
            definition=definition(
                factors=[],
                funding_plan={
                    "currency": "hkd",
                    "target_amount": "100000",
                },
            ),
        )
    )
    assert request.definition.factors == []
    assert request.definition.funding_plan is not None
    assert request.definition.funding_plan.currency == "HKD"
    assert request.definition.funding_plan.target_amount == 100_000


def test_goal_has_no_completed_lifecycle_or_legacy_status_field() -> None:
    with pytest.raises(ValidationError):
        GoalCreateRequest.model_validate(
            create_request_payload(
                lifecycle_state="completed",
            )
        )
    assert "status" not in GoalCreateRequest.model_json_schema()["properties"]
    assert "lifecycle_state" not in GoalCreateRequest.model_json_schema()["properties"]
