"""One posted basis keeps complete months and clamped MTD comparisons aligned."""

from calendar import monthrange
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import Date, Numeric, String, event, literal, select, union_all

from tests.support.vql_database import relational_session
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories import analytics as module


@pytest.mark.parametrize(
    "today",
    [
        date(2026, 1, 31),
        date(2026, 3, 31),
        date(2024, 3, 31),
        date(2026, 4, 30),
        date(2026, 2, 28),
        date(2026, 10, 1),
    ],
)
async def test_one_basis_preserves_mtd_clamping_complete_months_and_currency_scope(
    monkeypatch, today
):
    ledger_id = uuid4()
    repo = module.LedgerAnalyticsRepository(
        market_data_provider=object(), owner_user_id=str(uuid4())
    )
    repo._analytics_ledger_id = AsyncMock(return_value=ledger_id)
    repo._reporting_currency = AsyncMock(return_value="HKD")
    current_start = today.replace(day=1)
    prior_last = current_start - timedelta(days=1)
    prior_start = prior_last.replace(day=1)
    prior_end = prior_start.replace(
        day=min(today.day, monthrange(prior_start.year, prior_start.month)[1])
    )
    rows = [
        {
            "transaction_date": current_start,
            "type": "expense",
            "amount_base": Decimal("1.11"),
        },
        {
            "transaction_date": current_start,
            "type": "income",
            "amount_base": Decimal("3.33"),
        },
        {
            "transaction_date": prior_end,
            "type": "expense",
            "amount_base": Decimal("9.99"),
        },
        {
            "transaction_date": prior_end,
            "type": "income",
            "amount_base": Decimal("2.22"),
        },
    ]
    if prior_end < prior_last:
        rows.append(
            {
                "transaction_date": prior_end + timedelta(days=1),
                "type": "expense",
                "amount_base": Decimal("88.88"),
            }
        )
    source = union_all(
        *(
            select(
                literal(row["transaction_date"], Date).label("transaction_date"),
                literal(row["type"], String).label("type"),
                literal(row["amount_base"], Numeric).label("amount_base"),
            )
            for row in rows
        )
    ).subquery()
    repo.reporting_flow_relation = AsyncMock(return_value=select(source))
    repo.load_posted_flow_rows = AsyncMock(side_effect=AssertionError("row expansion"))
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS, months=3, as_of=today
    )
    async with relational_session() as session:

        @asynccontextmanager
        async def scope():
            yield session

        monkeypatch.setattr(module, "session_scope", scope)
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)

        connection = await session.connection()
        event.listen(connection.sync_connection, "before_cursor_execute", capture)
        try:
            result = await repo.get_flow_summary_inputs(window=window)
        finally:
            event.remove(connection.sync_connection, "before_cursor_execute", capture)

        comparisons = await repo.get_mtd_comparisons(as_of=today)
    assert comparisons == {"expense": result.expense_mtd, "income": result.income_mtd}

    assert len(statements) == 1
    assert "SUM(" in statements[0].upper()
    assert (
        repo._analytics_ledger_id.await_count
        == repo._reporting_currency.await_count
        == 2
    )
    repo.load_posted_flow_rows.assert_not_awaited()
    repo.reporting_flow_relation.assert_any_await(
        session=session,
        ledger_id=ledger_id,
        base_currency="HKD",
        start_bound=window.start_date,
        end_bound=today,
        respect_ei_exclusion=True,
    )
    repo.reporting_flow_relation.assert_any_await(
        session=session,
        ledger_id=ledger_id,
        base_currency="HKD",
        start_bound=prior_start,
        end_bound=today,
        tag=None,
        respect_ei_exclusion=True,
    )
    assert result.scope.ledger_id == str(ledger_id)
    periods = {
        "current_period": {
            "start_date": current_start.isoformat(),
            "end_date": today.isoformat(),
        },
        "prior_period": {
            "start_date": prior_start.isoformat(),
            "end_date": prior_end.isoformat(),
        },
    }
    assert result.expense_mtd == {
        **periods,
        "current_mtd_expense": Decimal("1.11"),
        "prior_mtd_expense": Decimal("9.99"),
    }
    assert result.income_mtd == {
        **periods,
        "current_mtd_income": Decimal("3.33"),
        "prior_mtd_income": Decimal("2.22"),
    }
    series = sorted(result.cash_flow, key=lambda row: row["period"])
    assert [row["income"] for row in series] == [0, 0, Decimal("2.22")]
    assert [row["expense"] for row in series] == [
        0,
        0,
        Decimal("98.87") if prior_end < prior_last else Decimal("9.99"),
    ]
    assert [row["transaction_count"] for row in series] == [
        0,
        0,
        3 if prior_end < prior_last else 2,
    ]
    assert all(not row["is_partial"] for row in result.cash_flow)


async def test_owner_resolution_failure_never_reads_another_ledger(monkeypatch):
    @asynccontextmanager
    async def scope():
        yield object()

    monkeypatch.setattr(module, "session_scope", scope)
    repo = module.LedgerAnalyticsRepository(
        market_data_provider=object(), owner_user_id=str(uuid4())
    )
    repo._analytics_ledger_id = AsyncMock(side_effect=ValueError("Ledger not found"))
    repo.load_posted_flow_rows = AsyncMock()
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS, months=3, as_of=date(2026, 10, 20)
    )
    with pytest.raises(ValueError, match="Ledger not found"):
        await repo.get_flow_summary_inputs(window=window)
    repo.load_posted_flow_rows.assert_not_awaited()


@pytest.mark.parametrize(
    ("currency", "large", "quantum"),
    [
        ("JPY", "9007199254740993", "1"),
        ("HKD", "90071992547409.91", "0.01"),
        ("KWD", "90071992547409.911", "0.001"),
        ("CLF", "90071992547409.9111", "0.0001"),
    ],
)
async def test_mtd_and_monthly_amounts_agree_through_both_report_encodings(
    monkeypatch, currency, large, quantum
):
    from vestry.financial.flow_summary import FinancialFlowSummaryReader
    from vestry.financial.reports import build_report
    from vestry.domain.financial_metrics import MonthlyCashFlow, RunwayMetric
    from vestry.ledger.services.reported_flow import reported_amount

    today = date(2026, 10, 20)
    prior = date(2026, 9, 20)
    # A foreign posting of 1 converts to half a minor unit. Two such postings
    # each round up. Rounding after aggregation would lose a minor unit.
    rate = Decimal(quantum) / 2
    foreign_large = Decimal(large) / rate
    postings = [
        (today, "expense", foreign_large),
        (today, "income", 1),
        (today, "income", 1),
        (prior, "income", foreign_large),
        (prior, "expense", 1),
        (prior, "expense", 1),
    ]
    source = union_all(
        *(
            select(
                literal(day, Date).label("transaction_date"),
                literal(kind, String).label("type"),
                reported_amount(literal(amount, Numeric), rate, currency).label(
                    "amount_base"
                ),
            )
            for day, kind, amount in postings
        )
    ).subquery()
    repo = module.LedgerAnalyticsRepository(
        market_data_provider=object(), owner_user_id=str(uuid4())
    )
    repo._analytics_ledger_id = AsyncMock(return_value=uuid4())
    repo._reporting_currency = AsyncMock(return_value=currency)
    repo.reporting_flow_relation = AsyncMock(return_value=select(source))
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.TRAILING_MONTHS, months=2, as_of=today
    )
    async with relational_session() as session:

        @asynccontextmanager
        async def scope():
            yield session

        monkeypatch.setattr(module, "session_scope", scope)
        comparisons = await repo.get_mtd_comparisons("Kiona", as_of=today)
        repo.reporting_flow_relation.assert_awaited_once_with(
            session=session,
            ledger_id=repo._analytics_ledger_id.return_value,
            base_currency=currency,
            start_bound=prior.replace(day=1),
            end_bound=today,
            tag="Kiona",
            respect_ei_exclusion=True,
        )
        basis = await repo.get_flow_summary_inputs(window=window)
        summary = await FinancialFlowSummaryReader(repo).read(as_of=today)

    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=MonthlyCashFlow.from_rows(basis.cash_flow),
        burn_stats=dict.fromkeys(("mean", "median", "std", "mad"), 0),
        runway=RunwayMetric.unavailable(),
        tx_count=len(postings),
        reporting_currency=currency,
        expense_mtd_month=comparisons["expense"],
        income_mtd_month=comparisons["income"],
    )
    tiny = str(Decimal(quantum) * 2)
    for result in (report, summary):
        metrics = result.model_dump(mode="json")["metrics"]
        for kind, current, previous in (
            ("expense", large, tiny),
            ("income", tiny, large),
        ):
            mtd = metrics[f"{kind}_mtd_month"]
            assert mtd[f"current_mtd_{kind}"] == current
            assert mtd[f"prior_mtd_{kind}"] == previous
            monthly = {row["period"]: row[kind] for row in metrics["cash_flow"]}
            assert Decimal(monthly["2026-09"]) == Decimal(previous)
            if result is report:
                assert Decimal(monthly["2026-10"]) == Decimal(current)
