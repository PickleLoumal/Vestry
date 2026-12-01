from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import StringIO
from unittest.mock import AsyncMock

import pytest

from vestry.domain.entities.transaction import Transaction, TransactionType

pytest.importorskip("rich")
from rich.console import Console

from vestry.cli import transaction_query


@pytest.fixture
def expense():
    return Transaction(
        id="t1",
        journal_entry_id="j1",
        entry_kind="expense",
        transaction_type=TransactionType.EXPENSE,
        amount=Decimal("48"),
        currency="HKD",
        date=date(2026, 10, 3),
        description="[bold]Lunch[/bold]",
        source_account="[blue]Cash[/blue]",
        category="[i]Meals[/i]",
    )


def test_single_currency_summary_preserves_literal_labels(expense):
    output = StringIO()
    Console(file=output, width=140, color_system=None).print(
        transaction_query.render_transactions([expense], title="Today")
    )
    text = output.getvalue()
    assert "Today · 1 transaction" in text
    for label in (expense.description, expense.source_account, expense.category):
        assert label in text
    assert "EXPENSE 48.00 HKD    INCOME 0.00 HKD    NET -48.00 HKD" in text


def test_slash_query_shows_separate_totals_in_each_currency(monkeypatch, expense):
    from vestry.cli import repl

    jpy = replace(expense, currency="JPY", amount=Decimal("100"))
    kwd = replace(expense, currency="KWD", amount=Decimal("1.234"))
    income = replace(
        kwd, amount=Decimal("2.005"), transaction_type=TransactionType.INCOME
    )
    transfer = replace(
        jpy, amount=Decimal("500"), transaction_type=TransactionType.TRANSFER
    )
    read = AsyncMock(return_value=[jpy, kwd, income, transfer])
    monkeypatch.setattr(transaction_query, "initialize_ledger_engine", AsyncMock())
    monkeypatch.setattr(
        transaction_query.LedgerTransactionRepository, "get_by_date_range", read
    )
    monkeypatch.setattr(transaction_query, "ledger_business_date", lambda: expense.date)
    output = StringIO()
    monkeypatch.setattr(
        repl, "console", Console(file=output, width=140, color_system=None)
    )

    repl.run_slash_command("/query week")

    read.assert_awaited_once_with(start_date=date(2026, 9, 28), end_date=expense.date)
    text = output.getvalue()
    assert "This week · 4 transactions" in text
    for label in (expense.description, expense.source_account, expense.category):
        assert label in text
    assert "500 JPY" in text
    assert "1.234 KWD" in text
    summaries = [
        line.strip() for line in text.splitlines() if line.startswith("EXPENSE ")
    ]
    assert summaries == [
        "EXPENSE 100 JPY    INCOME 0 JPY    NET -100 JPY",
        "EXPENSE 1.234 KWD    INCOME 2.005 KWD    NET 0.771 KWD",
    ]
