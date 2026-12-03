from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.goals import (
    GoalContributionRequest,
    GoalCreateRequest,
    GoalFundingBindRequest,
    GoalFundingRebindRequest,
    GoalFundingUnbindRequest,
    GoalReleaseRequest,
)


def _definition(*, target_amount: object = "100000") -> dict[str, object]:
    return {
        "title": "Emergency fund",
        "purpose": "Maintain liquid reserves.",
        "priority": "medium",
        "effective_from": "2026-08-07",
        "factors": [],
        "funding_plan": {
            "currency": "hkd",
            "target_amount": target_amount,
        },
    }


def _expected_state(*, binding_revision: int | None) -> dict[str, object]:
    return {
        "definition_revision_id": "definition-1",
        "lifecycle_state": "draft",
        "funding_binding_revision": binding_revision,
    }


def _transfer_payload(direction: str) -> dict[str, object]:
    return {
        "goal_id": "goal-1",
        "direction": direction,
        "counterparty_account_id": "account-1",
        "amount": "100.00",
        "expected_definition_revision_id": "definition-1",
        "expected_lifecycle_state": "active",
        "expected_funding_account_id": "funding-account-1",
        "expected_binding_revision": 1,
        "expected_funding_amount": "500.00",
        "expected_source_available_balance": "1000.00",
        "expected_source_currency": "HKD",
        "expected_destination_currency": "HKD",
        "expected_quote_date": "2026-08-07",
        "expected_system_fx_rate": "1",
    }


def test_funding_plan_is_revisioned_intent_and_create_is_always_draft() -> None:
    request = GoalCreateRequest.model_validate(
        {
            "idempotency_key": "goal-create-0001",
            "definition": _definition(),
        }
    )

    assert request.definition.factors == []
    assert request.definition.funding_plan is not None
    assert request.definition.funding_plan.currency == "HKD"
    assert request.definition.funding_plan.target_amount == Decimal("100000")
    assert "lifecycle_state" not in GoalCreateRequest.model_fields


def test_operational_funding_mode_and_account_belong_to_bind_command() -> None:
    with pytest.raises(ValidationError, match="existing_account_id"):
        GoalFundingBindRequest.model_validate(
            {
                "funding_mode": "existing",
                "expected_state": _expected_state(binding_revision=None),
                "idempotency_key": "goal-bind-0001",
            }
        )

    request = GoalFundingBindRequest.model_validate(
        {
            "funding_mode": "existing",
            "existing_account_id": "account-1",
            "expected_state": _expected_state(binding_revision=None),
            "idempotency_key": "goal-bind-0002",
        }
    )

    assert request.existing_account_id == "account-1"
    assert "currency" not in GoalFundingBindRequest.model_fields


def test_bind_rebind_and_unbind_freeze_possible_binding_state() -> None:
    with pytest.raises(ValidationError, match="no active binding revision"):
        GoalFundingBindRequest.model_validate(
            {
                "funding_mode": "virtual",
                "expected_state": _expected_state(binding_revision=1),
                "idempotency_key": "goal-bind-0003",
            }
        )

    with pytest.raises(ValidationError, match="active binding revision"):
        GoalFundingRebindRequest.model_validate(
            {
                "funding_mode": "virtual",
                "expected_state": _expected_state(binding_revision=None),
                "funds_disposition": "transfer",
                "expected_funding_source_revision": "source-revision-1",
                "idempotency_key": "goal-rebind-0001",
            }
        )

    with pytest.raises(ValidationError, match="active binding revision"):
        GoalFundingUnbindRequest.model_validate(
            {
                "expected_state": _expected_state(binding_revision=None),
                "idempotency_key": "goal-unbind-0001",
            }
        )


@pytest.mark.parametrize("quantity", [100000, 100000.0, "+100000", "1e5", "01"])
def test_goal_decimal_wire_rejects_noncanonical_quantities(quantity: object) -> None:
    with pytest.raises(ValidationError, match="canonical plain decimal strings"):
        GoalCreateRequest.model_validate(
            {
                "idempotency_key": "goal-create-0002",
                "definition": _definition(target_amount=quantity),
            }
        )


def test_goal_decimal_serializes_as_an_exact_json_string() -> None:
    request = GoalCreateRequest.model_validate(
        {
            "idempotency_key": "goal-create-0003",
            "definition": _definition(target_amount="100000.00"),
        }
    )

    assert (
        request.model_dump(mode="json")["definition"]["funding_plan"]["target_amount"]
        == "100000.00"
    )


@pytest.mark.parametrize(
    ("request_model", "direction"),
    [
        (GoalContributionRequest, "contribution"),
        (GoalReleaseRequest, "release"),
    ],
)
def test_goal_funds_request_requires_complete_fx_fee_money_pair(
    request_model,
    direction: str,
) -> None:
    write_payload = _transfer_payload(direction)
    write_payload["fx_fee_amount"] = "1.00"

    with pytest.raises(ValidationError, match="must be provided together"):
        request_model.model_validate(
            {
                "write_payload": write_payload,
                "idempotency_key": f"goal-{direction}-0001",
            }
        )


def test_legacy_embedded_funding_and_initial_contribution_are_rejected() -> None:
    definition = _definition()
    definition["funding"] = {
        "funding_mode": "virtual",
        "initial_contribution": {"amount": "100"},
    }

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        GoalCreateRequest.model_validate(
            {
                "idempotency_key": "goal-create-0004",
                "definition": definition,
            }
        )


def test_legacy_create_lifecycle_and_metadata_are_rejected() -> None:
    definition = _definition()
    definition["metadata"] = {"source": "chat"}

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        GoalCreateRequest.model_validate(
            {
                "idempotency_key": "goal-create-0005",
                "lifecycle_state": "active",
                "definition": definition,
            }
        )
