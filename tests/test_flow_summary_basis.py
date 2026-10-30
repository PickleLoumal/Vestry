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

    assert len(statements) == 1
    assert "SUM(" in statements[0].upper()
    repo._analytics_ledger_id.assert_awaited_once()
    repo._reporting_currency.assert_awaited_once_with(session, ledger_id)
    repo.load_posted_flow_rows.assert_not_awaited()
    repo.reporting_flow_relation.assert_awaited_once_with(
        session=session,
        ledger_id=ledger_id,
        base_currency="HKD",
        start_bound=window.start_date,
        end_bound=today,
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
