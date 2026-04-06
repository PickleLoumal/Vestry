import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.budgets import BudgetResponse, BudgetUpsertRequest


def test_budget_scope_request_and_response_support_tag_scope() -> None:
    request = BudgetUpsertRequest(
        period_type="month",
        period_value="2026-04",
        amount=3200,
        currency="HKD",
        scope_type="tag",
        scope_value="日常",
        scope_ref_id=None,
    )

    response = BudgetResponse.model_validate(
        {
            "id": "budget-1",
            "period_type": "month",
            "period_value": "2026-04",
            "amount": 3200.0,
            "currency": "HKD",
            "budget_amount_original": 3200.0,
            "budget_currency_original": "HKD",
            "comparison_amount_base": 3200.0,
            "comparison_currency": "HKD",
            "comparison_policy": "fixed_at_create",
            "scope_type": "tag",
            "scope_value": "日常",
            "scope_ref_id": None,
        }
    )

    assert request.scope_type == "tag"
    assert request.scope_value == "日常"
    assert response.scope_type == "tag"
    assert response.scope_value == "日常"


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (
            {
                "period_type": "month",
                "period_value": "2026-04",
                "amount": 3200,
                "currency": "HKD",
                "scope_type": "total",
                "scope_value": "日常",
            },
            "total scope cannot include",
        ),
        (
            {
                "period_type": "month",
                "period_value": "2026-04",
                "amount": 3200,
                "currency": "HKD",
                "scope_type": "category",
            },
            "category scope requires scope_ref_id",
        ),
        (
            {
                "period_type": "month",
                "period_value": "2026-04",
                "amount": 3200,
                "currency": "HKD",
                "scope_type": "tag",
                "scope_value": "日常",
                "scope_ref_id": "9f4c2f88-4551-40d2-bc90-7f2f1dab6dd6",
            },
            "tag scope cannot include",
        ),
        (
            {
                "period_type": "month",
                "period_value": "2026-04",
                "amount": 3200,
                "currency": "HKD",
                "scope_type": "category",
                "category_id": "11111111-1111-1111-1111-111111111111",
                "scope_ref_id": "22222222-2222-2222-2222-222222222222",
            },
            "must match scope_ref_id",
        ),
    ],
)
def test_budget_scope_request_rejects_invalid_scope_combinations(
    payload: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        BudgetUpsertRequest(**payload)


def test_budget_scope_request_infers_category_scope_from_legacy_category_id() -> None:
    request = BudgetUpsertRequest(
        period_type="month",
        period_value="2026-04",
        amount=3200,
        currency="HKD",
        category_id="11111111-1111-1111-1111-111111111111",
    )

    assert request.scope_type == "category"
    assert request.scope_ref_id == "11111111-1111-1111-1111-111111111111"
    assert request.category_id == "11111111-1111-1111-1111-111111111111"
    assert request.scope_value is None


def test_budget_response_infers_category_scope_from_scope_ref_id() -> None:
    response = BudgetResponse.model_validate(
        {
            "id": "budget-1",
            "period_type": "month",
            "period_value": "2026-04",
            "amount": 3200.0,
            "currency": "HKD",
            "budget_amount_original": 3200.0,
            "budget_currency_original": "HKD",
            "comparison_amount_base": 3200.0,
            "comparison_currency": "HKD",
            "comparison_policy": "fixed_at_create",
            "scope_ref_id": "33333333-3333-3333-3333-333333333333",
        }
    )

    assert response.scope_type == "category"
    assert response.scope_ref_id == "33333333-3333-3333-3333-333333333333"
    assert response.category_id == "33333333-3333-3333-3333-333333333333"
    assert response.scope_value is None


def test_budget_upsert_request_rejects_non_month_period_type() -> None:
    with pytest.raises(ValidationError):
        BudgetUpsertRequest(
            period_type="year",
            period_value="2026",
            amount=3200,
            currency="HKD",
        )
