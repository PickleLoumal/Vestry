import json
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, create_autospec

import pytest

from vestry.automation import insight_worker
from vestry.automation.insight_worker import read_financial_context, read_insight_facts
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.domain.financial_metrics import LiquidityCoverage
from vestry.ledger.cashflow_windows import CashFlowWindowMode


@pytest.mark.asyncio
async def test_insight_serializes_native_liquidity_decimals_without_precision_loss(
    monkeypatch,
):
    coverage = LiquidityCoverage.calculate(
        liquid_assets=Decimal("1234567890123456.12"),
        average_monthly_expense=Decimal("120.00"),
    ).to_dict()
    snapshot = {"financial_context": {"liquidity_coverage": coverage}}
    client = SimpleNamespace(
        chat=AsyncMock(return_value='{"title":"Summary","text":"Synthetic summary"}'),
        close=AsyncMock(),
    )
    monkeypatch.setattr(insight_worker, "AsyncLLMClient", lambda **_: client)
    monkeypatch.setattr("vestry.prompts.receipts.record_usage", Mock())
    request = SimpleNamespace(
        provider="deepseek",
        model="synthetic",
        options={},
        instruction="Summarize",
        user_id="synthetic-owner",
        prompt_revision=None,
    )
    result = await insight_worker.generate_insight(request, snapshot)
    sent = json.loads(client.chat.call_args.kwargs["messages"][1]["content"])
    assert sent["financial_context"]["liquidity_coverage"] == {
        key: str(value) if isinstance(value, Decimal) else value
        for key, value in coverage.items()
    }
    assert isinstance(coverage["liquid_assets"], Decimal)
    assert result.title == "Summary"
    client.close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["budget", "daily_transactions"])
@pytest.mark.parametrize("has_today", [True, False])
async def test_language_uses_scoped_day_descriptions_before_memory(
    monkeypatch, kind, has_today
):
    day = "2026-10-17"
    request = SimpleNamespace(user_id="owner", input_scope={"kind": kind, "date": day})
    memories = SimpleNamespace(
        language_context=Mock(return_value=[{"text": "Use English"}])
    )
    today = [{"date": day, "description": "中医诊金"}] if has_today else []
    prior = [{"date": "2026-10-16", "description": "Breakfast"}]
    excluded = [{"date": day, "description": "信用卡还款"}] if has_today else []
    facts = (
        {"month_transactions": prior + today + excluded}
        if kind == "budget"
        else {
            "transactions_in_day_totals": today,
            "account_activity_excluded_from_day_totals": excluded,
            "prior_seven_days": {"transactions": prior},
        }
    )
    monkeypatch.setattr(insight_worker, "LedgerAnalyticsRepository", lambda **_: None)
    transaction_repo = Mock()
    monkeypatch.setattr(insight_worker, "LedgerTransactionRepository", transaction_repo)
    monkeypatch.setattr(
        insight_worker, "read_insight_facts", AsyncMock(return_value=facts)
    )
    monkeypatch.setattr(
        insight_worker, "read_financial_context", AsyncMock(return_value={})
    )
    result = await insight_worker.read_insight_snapshot(request, None, memories)
    context = result["language_context"]
    transaction_repo.assert_not_called()
    if has_today:
        assert context["day_transaction_descriptions"] == ["中医诊金", "信用卡还款"]
        assert context["memory"] == [{"text": "Use English"}]
        memories.language_context.assert_called_once_with("owner")
    else:
        assert context["day_transaction_descriptions"] == []
        assert context["recent_transaction_descriptions"] == ["Breakfast"]
        memories.language_context.assert_called_once_with("owner")


@pytest.mark.asyncio
async def test_financial_context_uses_complete_months_and_the_insight_cutoff():
    day = date(2026, 10, 17)
    fixtures = SimpleNamespace(
        get_monthly_cashflow=AsyncMock(
            return_value=[
                {
                    "period": "2026-09",
                    "income": Decimal("100"),
                    "expense": Decimal("120"),
                    "net": Decimal("-20"),
                    "is_partial": False,
                    "transaction_count": 9,
                },
            ]
        ),
        get_resilience_floor_inputs=AsyncMock(
            return_value={
                "currency": "HKD",
                "upcoming_deterministic_payments_30d": 10,
                "minimum_debt_service_30d": 20,
            }
        ),
        get_net_worth=AsyncMock(
            return_value={
                "net_worth": 150,
                "total_liabilities": 50,
                "financial_structure": {
                    "liquid_assets": 200,
                    "liquidity_coverage": {"months": 1.67},
                },
            }
        ),
    )
    repo = create_autospec(insight_worker.LedgerAnalyticsRepository, instance=True)
    for name in (
        "get_monthly_cashflow",
        "get_resilience_floor_inputs",
        "get_net_worth",
    ):
        getattr(repo, name).return_value = getattr(fixtures, name).return_value
    repo.resolved_ledger_id.return_value = "ledger-test"
    repo.get_reporting_currency.return_value = "HKD"
    context = await read_financial_context(repo, day)
    repo.get_monthly_cashflow.assert_awaited_once()
    scope = repo.get_monthly_cashflow.call_args.kwargs["scope"]
    assert scope.ledger_id == "ledger-test"
    assert scope.reporting_currency == "HKD"
    assert scope.window.mode == CashFlowWindowMode.COMPLETE_MONTHS
    assert scope.window.as_of == day
    assert scope.window.start_date == date(2026, 7, 1)
    assert scope.window.end_date == date(2026, 9, 30)
    repo.get_net_worth.assert_awaited_once_with(
        avg_monthly_expense=Decimal("120"), as_of=day
    )
    repo.get_resilience_floor_inputs.assert_awaited_once_with(as_of=day)
    assert context["completed_month_cash_flow"]["savings_rate_percent"] == -20
    assert context["upcoming_payments"]["total_due"] == 30
    assert context["completed_month_cash_flow"]["months"] == ["2026-09"]


@pytest.mark.asyncio
async def test_daily_comparison_uses_native_reporting_totals_not_raw_currency_sum(
    monkeypatch,
):
    day = date(2026, 10, 17)
    request = SimpleNamespace(
        user_id="owner", input_scope={"kind": "daily_transactions"}
    )
    rows = [
        Transaction(
            id=description,
            journal_entry_id=description,
            date=day,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal(amount),
            currency=currency,
            description=description,
            exclude_from_ei=excluded,
            category_path="Food",
            category_name="Food",
            category="Food",
            tags=[],
            entry_kind=kind,
            source_account_type="Liability",
            destination_account_type=None,
        )
        for amount, currency, description, excluded, kind in [
            ("15", "USD", "Dinner", False, "expense"),
            ("493.97", "HKD", "Installment", True, "installment_charge"),
        ]
    ]
    rows.append(
        Transaction(
            id="prior",
            journal_entry_id="prior",
            date=day - timedelta(days=2),
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("100"),
            currency="HKD",
            description="Prior dinner",
            entry_kind="expense",
        )
    )
    transactions = SimpleNamespace(get_by_date_range=AsyncMock(return_value=rows))
    monkeypatch.setattr(
        insight_worker, "LedgerTransactionRepository", lambda **_kwargs: transactions
    )
    repo = SimpleNamespace(
        get_cashflow_period=AsyncMock(
            return_value={
                "reporting_currency": "HKD",
                "buckets": [
                    *[{"income": Decimal("0"), "expense": Decimal("100")}] * 7,
                    {"income": Decimal("0"), "expense": Decimal("118")},
                ],
            }
        )
    )
    facts = await read_insight_facts(request, None, repo, day)
    repo.get_cashflow_period.assert_awaited_once_with(
        start_date=date(2026, 10, 10),
        end_date=day,
        buckets=tuple(
            (
                date(2026, 10, 10) + timedelta(days=i),
                date(2026, 10, 10) + timedelta(days=i),
            )
            for i in range(8)
        ),
    )
    transactions.get_by_date_range.assert_awaited_once_with(date(2026, 10, 10), day)
    assert facts["day_totals"]["expense"] == "118"
    assert facts["prior_seven_days"]["expense"] == "700"
    assert len(facts["prior_seven_days"]["daily_totals"]) == 7
    assert facts["prior_seven_days"]["transactions"][0]["date"] == "2026-10-15"
    assert facts["transactions_in_day_totals"][0]["currency"] == "USD"
    assert facts["reporting_currency"] == "HKD"
    assert [tx["description"] for tx in facts["transactions_in_day_totals"]] == [
        "Dinner"
    ]
    assert [
        tx["description"] for tx in facts["account_activity_excluded_from_day_totals"]
    ] == ["Installment"]


@pytest.mark.asyncio
async def test_budget_snapshot_retains_paid_events_and_pending_commitments(monkeypatch):
    from vestry.application.services.budget_plan import (
        BudgetForecast,
        BudgetPlanAvailable,
        BudgetPlanCategoryItem,
    )

    day = date(2026, 11, 5)
    # Projection fixture: service validation is covered by budget service tests.
    from vestry.ledger.budget_forecast import budget_scope_forecast

    forecast = BudgetForecast.model_validate(
        budget_scope_forecast(
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            as_of_date=day,
            allocated=Decimal("10000"),
            currency="HKD",
            components=[
                {
                    "daily_spend": [Decimal("8000")] + [Decimal(0)] * 4,
                    "daily_recurring_spend": [Decimal("8000")] + [Decimal(0)] * 4,
                    "history": [],
                    "commitments": [
                        {
                            "occurrence_key": "utility-nov",
                            "due_date": date(2026, 11, 20),
                            "amount": Decimal("200"),
                        }
                    ],
                }
            ],
        )
    )
    plan = BudgetPlanAvailable.model_construct(
        availability="available",
        month="2026-11",
        currency="HKD",
        categories=[
            BudgetPlanCategoryItem.model_construct(
                category_id="housing",
                category_name="Housing",
                forecast=forecast,
            )
        ],
    )
    service = SimpleNamespace(get_plan=AsyncMock(return_value=plan))
    monkeypatch.setattr(insight_worker, "BudgetPlanService", lambda _: service)
    monkeypatch.setattr(insight_worker, "LedgerBudgetRepository", lambda **_: None)
    transactions = SimpleNamespace(
        get_by_date_range=AsyncMock(
            return_value=[
                Transaction(
                    id="rent",
                    journal_entry_id="rent-entry",
                    date=date(2026, 11, 1),
                    transaction_type=TransactionType.EXPENSE,
                    amount=Decimal("8000"),
                    currency="HKD",
                    description="November rent paid",
                    notes="November rent in full",
                    entry_kind="subscription_charge",
                    category_id="housing",
                    subscription_name="Rent",
                ),
                Transaction(
                    id="repayment",
                    journal_entry_id="repayment-entry",
                    date=day,
                    transaction_type=TransactionType.TRANSFER,
                    amount=Decimal("500"),
                    currency="HKD",
                    description="Card repayment",
                    entry_kind="transfer",
                    exclude_from_budget=True,
                    exclude_from_ei=True,
                ),
            ]
        )
    )
    monkeypatch.setattr(
        insight_worker, "LedgerTransactionRepository", lambda **_: transactions
    )
    request = SimpleNamespace(
        user_id="owner", input_scope={"kind": "budget", "month": "2026-11"}
    )
    facts = await read_insight_facts(request, None, None, day)
    service.get_plan.assert_awaited_once_with(month="2026-11", as_of_date=day)
    transactions.get_by_date_range.assert_awaited_once_with(date(2026, 11, 1), day)
    projected = facts["categories"][0]["forecast"]
    assert Decimal(projected["spent"]) == Decimal("8000")
    assert projected["pending_amount"] == "200.00"
    assert projected["projection_method"] == "current_rate"
    assert projected["daily_points"][19]["forecast_spend"] == "200.00"
    assert facts["month_transactions"][0]["notes"] == "November rent in full"
    assert facts["month_transactions"][0]["subscription_name"] == "Rent"
    assert facts["month_transactions"][1]["exclude_from_budget"] is True
