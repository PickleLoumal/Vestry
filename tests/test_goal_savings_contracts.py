from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.goals import (
    GoalContributionRequest,
    GoalCreateRequest,
    GoalFundingMode,
    GoalKind,
    GoalReleaseRequest,
)


def test_active_virtual_savings_goal_does_not_require_metric_or_target() -> None:
    request = GoalCreateRequest.model_validate(
        {
            "title": "Emergency fund",
            "template_id": "savings_goal",
            "kind": "savings",
            "status": "active",
            "savings": {
                "funding_mode": "virtual",
                "currency": "HKD",
            },
        }
    )

    assert request.kind == GoalKind.SAVINGS
    assert request.primary_metric is None
    assert request.savings is not None
    assert request.savings.funding_mode == GoalFundingMode.VIRTUAL
    assert request.savings.currency == "HKD"
    assert request.savings.target_amount is None
    assert request.savings.initial_contribution is None


def test_savings_goal_cannot_be_created_as_archived() -> None:
    with pytest.raises(ValidationError, match="cannot be created as archived"):
        GoalCreateRequest.model_validate(
            {
                "title": "Inaccessible savings",
                "kind": "savings",
                "status": "archived",
                "savings": {
                    "funding_mode": "virtual",
                    "currency": "HKD",
                    "initial_contribution": {
                        "source_account_id": "account-cash",
                        "amount": "1000.00",
                    },
                },
            }
        )


def test_existing_account_savings_goal_accepts_optional_target() -> None:
    request = GoalCreateRequest.model_validate(
        {
            "title": "Home deposit",
            "template_id": "savings_goal",
            "kind": "savings",
            "status": "active",
            "savings": {
                "funding_mode": "existing",
                "existing_account_id": "account-home-deposit",
                "target_amount": "250000.00",
            },
        }
    )

    assert request.savings is not None
    assert request.savings.funding_mode == GoalFundingMode.EXISTING
    assert request.savings.existing_account_id == "account-home-deposit"
    assert request.savings.target_amount == Decimal("250000.00")
    assert request.savings.currency is None


def test_existing_account_savings_goal_requires_account_id() -> None:
    with pytest.raises(ValidationError):
        GoalCreateRequest.model_validate(
            {
                "title": "Emergency fund",
                "kind": "savings",
                "status": "active",
                "savings": {"funding_mode": "existing"},
            }
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("currency", "HKD"),
        (
            "initial_contribution",
            {"source_account_id": "account-cash", "amount": "1000.00"},
        ),
    ],
)
def test_existing_account_savings_goal_rejects_virtual_funding_fields(
    field: str,
    value: object,
) -> None:
    savings = {
        "funding_mode": "existing",
        "existing_account_id": "account-emergency-fund",
        field: value,
    }

    with pytest.raises(ValidationError):
        GoalCreateRequest.model_validate(
            {
                "title": "Emergency fund",
                "kind": "savings",
                "status": "active",
                "savings": savings,
            }
        )


def test_virtual_savings_goal_requires_currency() -> None:
    with pytest.raises(ValidationError):
        GoalCreateRequest.model_validate(
            {
                "title": "Emergency fund",
                "kind": "savings",
                "status": "active",
                "savings": {"funding_mode": "virtual"},
            }
        )


def test_virtual_savings_goal_accepts_initial_contribution_and_fx_execution() -> None:
    request = GoalCreateRequest.model_validate(
        {
            "title": "Japan trip",
            "kind": "savings",
            "status": "active",
            "savings": {
                "funding_mode": "virtual",
                "currency": "JPY",
                "target_amount": "500000",
                "initial_contribution": {
                    "source_account_id": "account-hkd-cash",
                    "amount": "1000.00",
                    "settled_amount": "19000",
                    "executed_fx_rate": "19",
                    "fx_fee_amount": "20.00",
                    "fx_fee_currency": "HKD",
                },
            },
        }
    )

    assert request.savings is not None
    contribution = request.savings.initial_contribution
    assert contribution is not None
    assert contribution.source_account_id == "account-hkd-cash"
    assert contribution.amount == Decimal("1000.00")
    assert contribution.settled_amount == Decimal("19000")
    assert contribution.executed_fx_rate == Decimal("19")
    assert contribution.fx_fee_amount == Decimal("20.00")
    assert contribution.fx_fee_currency == "HKD"


@pytest.mark.parametrize(
    ("request_model", "payload"),
    [
        (
            GoalContributionRequest,
            {
                "source_account_id": "account-hkd",
                "amount": 100,
                "fx_fee_amount": 1,
                "idempotency_key": "goal-fee-0001",
            },
        ),
        (
            GoalReleaseRequest,
            {
                "destination_account_id": "account-hkd",
                "amount": 100,
                "fx_fee_currency": "HKD",
                "idempotency_key": "goal-fee-0002",
            },
        ),
    ],
)
def test_goal_funds_request_requires_complete_fx_fee_money_pair(
    request_model,
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="must be provided together"):
        request_model.model_validate(payload)


def test_goal_funds_request_normalizes_fx_fee_currency() -> None:
    request = GoalContributionRequest.model_validate(
        {
            "source_account_id": "account-hkd",
            "amount": 100,
            "fx_fee_amount": 1,
            "fx_fee_currency": "hkd",
            "idempotency_key": "goal-fee-0003",
        }
    )

    assert request.fx_fee_currency == "HKD"


@pytest.mark.parametrize(
    "initial_contribution",
    [
        {"amount": "100.00"},
        {"source_account_id": "account-cash", "amount": "0"},
        {"source_account_id": "account-cash", "amount": "-0.01"},
    ],
)
def test_initial_contribution_requires_source_and_positive_amount(
    initial_contribution: dict[str, str],
) -> None:
    with pytest.raises(ValidationError):
        GoalCreateRequest.model_validate(
            {
                "title": "Emergency fund",
                "kind": "savings",
                "status": "active",
                "savings": {
                    "funding_mode": "virtual",
                    "currency": "HKD",
                    "initial_contribution": initial_contribution,
                },
            }
        )


def test_active_quantified_goal_still_requires_primary_metric() -> None:
    with pytest.raises(ValidationError, match="primary_metric is required"):
        GoalCreateRequest.model_validate(
            {
                "title": "Keep runway above five months",
                "kind": "quantified",
                "status": "active",
            }
        )
