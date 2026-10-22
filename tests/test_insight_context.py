from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from vestry.automation import insight_worker
from vestry.automation.insight_worker import read_financial_context, read_insight_facts
from vestry.ledger.cashflow_windows import CashFlowWindowMode


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["budget", "daily_transactions"])
@pytest.mark.parametrize(
    "memory", [[], [{"title": "Language", "text": "Reply in Chinese."}]]
)
async def test_both_insights_receive_actor_memory_and_the_same_recent_language_sample(
    monkeypatch, kind, memory
):
    today = date(2026, 10, 22)
    request = SimpleNamespace(
        user_id="owner", input_scope={"kind": kind, "date": "2026-10-17"}
    )
    memories = SimpleNamespace(language_context=Mock(return_value=memory))
    transactions = SimpleNamespace(
        get_all=AsyncMock(return_value=[SimpleNamespace(description="早餐")])
    )
    monkeypatch.setattr(insight_worker, "ledger_business_date", lambda: today)
    monkeypatch.setattr(
        insight_worker, "LedgerAnalyticsRepository", lambda **_kwargs: None
    )
    monkeypatch.setattr(
        insight_worker, "LedgerTransactionRepository", lambda **_kwargs: transactions
    )
    monkeypatch.setattr(
        insight_worker, "read_insight_facts", AsyncMock(return_value={})
    )
    monkeypatch.setattr(
        insight_worker, "read_financial_context", AsyncMock(return_value={})
    )

    result = await insight_worker.read_insight_snapshot(request, None, memories)

    memories.language_context.assert_called_once_with("owner")
    transactions.get_all.assert_awaited_once_with(limit=40, max_pages=1, as_of=today)
    assert result["language_context"] == {
        "memory": memory,
        "recent_transaction_descriptions": ["早餐"],
    }


@pytest.mark.asyncio
async def test_financial_context_uses_complete_months_and_the_insight_cutoff():
    day = date(2026, 10, 17)
    repo = SimpleNamespace(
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
    context = await read_financial_context(repo, day)
    repo.get_monthly_cashflow.assert_awaited_once_with(
        months=3,
        window_mode=CashFlowWindowMode.COMPLETE_MONTHS,
        as_of=day,
    )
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
        SimpleNamespace(
            transaction_type=SimpleNamespace(value="expense"),
            amount=amount,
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
    transactions = SimpleNamespace(get_by_date_range=AsyncMock(return_value=rows))
    monkeypatch.setattr(
        insight_worker, "LedgerTransactionRepository", lambda **_kwargs: transactions
    )
    repo = SimpleNamespace(
        get_cashflow_period=AsyncMock(
            return_value={
                "reporting_currency": "HKD",
                "buckets": [
                    {"income": Decimal("0"), "expense": Decimal("700")},
                    {"income": Decimal("0"), "expense": Decimal("118")},
                ],
            }
        )
    )
    facts = await read_insight_facts(request, None, repo, day)
    repo.get_cashflow_period.assert_awaited_once_with(
        start_date=date(2026, 10, 10),
        end_date=day,
        buckets=((date(2026, 10, 10), date(2026, 10, 16)), (day, day)),
    )
    transactions.get_by_date_range.assert_awaited_once_with(day, day)
    assert facts["day_totals"]["expense"] == "118"
    assert facts["prior_seven_days"]["average_daily_expense"] == "100.00"
    assert facts["reporting_currency"] == "HKD"
    assert [tx["description"] for tx in facts["transactions_in_day_totals"]] == [
        "Dinner"
    ]
    assert [
        tx["description"] for tx in facts["account_activity_excluded_from_day_totals"]
    ] == ["Installment"]
