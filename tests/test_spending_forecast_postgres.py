"""Unified forecast against migrated, disposable PostgreSQL and real posted flows."""

import os
from decimal import Decimal as D
from uuid import uuid4

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.test_credit_card_payment_postgres_integration import _delete_test_ledger
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.budget_plan import BudgetPlanService
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.routers.budgets import router

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def populate(case):
    category_id = case["expense_category"]
    for month in (4, 6, 9, 10):
        for amount, exclude_budget, exclude_ei in [
            ("10.01", False, True),
            ("100.02", True, False),
        ]:
            await case["transactions"].create(
                {
                    "type": "expense",
                    "source_account_id": case["card"],
                    "amount": amount,
                    "currency": "HKD",
                    "date": f"2026-{month:02d}-02",
                    "description": "Synthetic forecast",
                    "category_id": category_id,
                    "tags": ["Daily Expenses"],
                    "exclude_from_budget": exclude_budget,
                    "exclude_from_ei": exclude_ei,
                }
            )
    repository = LedgerBudgetRepository(
        market_data_provider=case["transactions"]._market_data_provider
    )
    await repository.save_plan(
        scope="this_month",
        month="2026-10",
        total_amount=D(1000),
        currency="HKD",
        allocations=[{"category_id": category_id, "amount": D(1000)}],
    )
    return repository, category_id


async def test_http_vql_execution_and_monthly_outlook_have_one_basis(card_case):
    c = card_case
    repository, category_id = await populate(c)
    c["http"]._transport.app.include_router(router, prefix="/budgets")
    response = await c["http"].get(
        "/budgets/forecast", params={"as_of_date": TODAY.isoformat()}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert all(
        "calculation" not in point
        for series in payload["series"]
        for point in series["points"]
    )
    total = next(s for s in payload["series"] if s["scope"] == "total")
    category = next(s for s in payload["series"] if s["identity"] == category_id)
    assert total["current_spend"] == category["current_spend"] == 10.01
    assert len(total["points"]) == 12
    assert [p["actual_spend"] for p in total["points"][:6]] == [
        10.01,
        0,
        10.01,
        0,
        0,
        10.01,
    ]
    plan = await BudgetPlanService(repository).get_plan(
        month="2026-10", as_of_date=TODAY
    )
    assert (
        D(str(total["projected_month_end_amount"]))
        == plan.forecast.projected_month_end_amount
    )
    planned_category = next(item for item in plan.categories if item.category_id == category_id)
    assert (
        planned_category.forecast.projected_month_end_amount
        == plan.forecast.projected_month_end_amount
    )
    assert plan.daily_budget_amount == plan.forecast.daily_budget_amount
    assert all(
        item.daily_budget_amount == item.forecast.daily_budget_amount
        for item in [*plan.categories, *plan.tags]
    )
    engine = build_domain_engine(c["transactions"]._market_data_provider)
    result = await engine.execute(
        {
            "queries": [
                {
                    "name": "forecast",
                    "domain": "budget",
                    "view": "forecast",
                    "parameters": {"as_of": TODAY.isoformat()},
                }
            ],
            "views": [
                {
                    "name": "outlook",
                    "source": "forecast",
                    "columns": [
                        "scope",
                        "identity",
                        "month",
                        "actual_spend",
                        "forecast_total_spend",
                    ],
                }
            ],
            "outputs": ["outlook"],
        }
    )
    rows = scalar_datasets(result)["outlook"]["rows"]
    current = next(
        row for row in rows if row["scope"] == "total" and row["month"] == "2026-10"
    )
    assert D(current["actual_spend"]) == D("10.01")
    assert (
        D(current["forecast_total_spend"]) == plan.forecast.projected_month_end_amount
    )
    assert_proof(result, "outlook")


async def test_account_scope_is_explicit_and_cannot_cross_owner(card_case):
    c = card_case
    repository, _ = await populate(c)
    result = await BudgetPlanService(repository).get_forecast(
        as_of_date=TODAY, account_id=c["card"]
    )
    assert result.query_scope["respect_budget_exclusion"] is False
    assert next(s for s in result.series if s.scope == "total").current_spend == D(
        "110.03"
    )
    other = await BudgetPlanService(repository).get_forecast(
        as_of_date=TODAY, account_id=c["cash"]
    )
    assert next(s for s in other.series if s.scope == "total").current_spend == 0
    with ledger_owner_scope(str(uuid4())):
        empty_ledger = await LedgerRepository().ensure_primary_ledger()
        outsider = LedgerBudgetRepository(
            market_data_provider=c["transactions"]._market_data_provider
        )
        with pytest.raises(ValueError, match="Account not found"):
            await outsider.get_forecast(as_of_date=TODAY, account_id=c["card"])
        await _delete_test_ledger(empty_ledger)


async def test_forecast_without_budget_plan_uses_posted_activity(card_case):
    c = card_case
    await c["transactions"].create(
        {
            "type": "expense",
            "source_account_id": c["card"],
            "category_id": c["expense_category"],
            "tags": ["Daily Expenses"],
            "amount": "12.34",
            "currency": "HKD",
            "date": "2026-10-01",
            "description": "Synthetic no-plan expense",
        }
    )
    repository = LedgerBudgetRepository(
        market_data_provider=c["transactions"]._market_data_provider
    )
    service = BudgetPlanService(repository)
    assert (
        await service.get_plan(month="2026-10", as_of_date=TODAY)
    ).availability == "unavailable"
    result = await service.get_forecast(as_of_date=TODAY)
    total = next(s for s in result.series if s.scope == "total")
    assert total.current_spend == D("12.34")
    assert total.points[6].forecast_total_spend == D("12.34")
    assert total.points[7].forecast_total_spend == 0


async def test_first_http_read_initializes_owner_before_readonly_snapshot(card_case):
    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user

    c = card_case
    app = c["http"]._transport.app
    app.include_router(router, prefix="/budgets")
    owner = uuid4()
    previous = app.dependency_overrides[get_current_user]
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=owner,
        username="new-forecast-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    empty_ledger = None
    try:
        with ledger_owner_scope(str(owner)):
            response = await c["http"].get(
                "/budgets/forecast", params={"as_of_date": TODAY.isoformat()}
            )
            assert response.status_code == 200, response.text
            payload = response.json()
            empty_ledger = payload["ledger_id"]
            assert empty_ledger != str(c["ledger"])
            total = next(s for s in payload["series"] if s["scope"] == "total")
            assert total["current_spend"] == 0
            denied = await c["http"].get(
                "/budgets/forecast",
                params={
                    "as_of_date": TODAY.isoformat(),
                    "account_id": c["card"],
                },
            )
            assert denied.status_code == 400
            assert denied.json()["detail"] == "Account not found"
    finally:
        app.dependency_overrides[get_current_user] = previous
        if empty_ledger is not None:
            with ledger_owner_scope(str(owner)):
                await _delete_test_ledger(empty_ledger)
