from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import LedgerModel
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.presentation.schemas.budgets import (
    BudgetPlanSaveRequest,
    BudgetResponse,
    BudgetUpsertRequest,
)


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


def test_budget_plan_save_request_rejects_zero_total() -> None:
    with pytest.raises(ValidationError, match="greater than 0"):
        BudgetPlanSaveRequest(
            scope="this_month",
            month="2026-04",
            total_amount=0,
            currency="HKD",
        )


@pytest.mark.parametrize(
    "period_value",
    ["2026-13", "2026-00", "2026-2", "not-a-month"],
)
def test_budget_upsert_request_rejects_invalid_month(period_value: str) -> None:
    with pytest.raises(ValidationError):
        BudgetUpsertRequest(
            period_type="month",
            period_value=period_value,
            amount=3200,
            currency="HKD",
        )


# ---------------------------------------------------------------------------
# scope_family list filtering
# ---------------------------------------------------------------------------


class _FakeSession:
    def __init__(self, ledger: LedgerModel) -> None:
        self._ledger = ledger
        self._execute_result: list = []

    async def get(self, model, _key):
        if model is LedgerModel:
            return self._ledger
        return None

    async def execute(self, _stmt):
        class _Result:
            def __init__(self, rows):
                self._rows = rows

            def scalars(self):
                class _Scalars:
                    def __init__(self, rows):
                        self._rows = rows

                    def all(self):
                        return self._rows

                return _Scalars(self._rows)

        return _Result(self._execute_result)


def _make_budget_row(
    scope_type: str, scope_value: str | None = None
) -> SimpleNamespace:
    ref_id = uuid4() if scope_type == "category" else None
    return SimpleNamespace(
        id=uuid4(),
        ledger_id=uuid4(),
        period_type="month",
        period_value="2026-04",
        scope_type=scope_type,
        scope_value=scope_value,
        scope_ref_id=ref_id,
        category_id=ref_id,
        amount=Decimal("3000"),
        currency="HKD",
        budget_amount_original=Decimal("3000"),
        budget_currency_original="HKD",
        comparison_amount_base=Decimal("3000"),
        comparison_currency="HKD",
        comparison_policy="fixed_at_create",
    )


@pytest.mark.asyncio
async def test_list_budgets_scope_family_tag_filters_to_tag_rows(monkeypatch) -> None:
    ledger_id = uuid4()
    tag_row = _make_budget_row("tag", "日常")

    session = _FakeSession(
        LedgerModel(id=ledger_id, name="Primary", reporting_currency="HKD")
    )
    session._execute_result = [tag_row]  # only tag row returned by filtered query

    @asynccontextmanager
    async def _fake_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr("vestry.ledger.repositories.budget.session_scope", _fake_scope)
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    rows = await repo.list(scope_family="tag")
    assert all(r["scope_type"] == "tag" for r in rows)


@pytest.mark.asyncio
async def test_list_budgets_scope_family_category_filters_to_category_rows(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    cat_row = _make_budget_row("category")

    session = _FakeSession(
        LedgerModel(id=ledger_id, name="Primary", reporting_currency="HKD")
    )
    session._execute_result = [cat_row]

    @asynccontextmanager
    async def _fake_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr("vestry.ledger.repositories.budget.session_scope", _fake_scope)
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    rows = await repo.list(scope_family="category")
    assert all(r["scope_type"] == "category" for r in rows)


@pytest.mark.asyncio
async def test_get_budget_vs_spending_rejects_invalid_scope_family(monkeypatch) -> None:
    ledger_id = uuid4()
    session = _FakeSession(
        LedgerModel(id=ledger_id, name="Primary", reporting_currency="HKD")
    )

    @asynccontextmanager
    async def _fake_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr("vestry.ledger.repositories.budget.session_scope", _fake_scope)
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="scope_family must be"):
        await repo.get_budget_vs_spending(
            period_type="month",
            period_value="2026-04",
            scope_family="invalid_value",
        )
