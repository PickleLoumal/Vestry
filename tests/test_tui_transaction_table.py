from datetime import date
from decimal import Decimal
from io import StringIO

import pytest

from vestry.domain.entities.transaction import Transaction, TransactionType


def test_transaction_table_preserves_literal_labels_and_expense_total():
    pytest.importorskip("textual")
    from rich.console import Console

    from vestry.cli.tui.widgets.tx_table import build_transaction_table

    transaction = Transaction(
        id="t1",
        journal_entry_id="j1",
        entry_kind="expense",
        transaction_type=TransactionType.EXPENSE,
        amount=Decimal("48"),
        currency="HKD",
        date=date(2026, 10, 3),
        description="[bold]Lunch[/]",
        source_account="[blue]Cash[/]",
        category="[i]Meals[/]",
    )
    table, summary = build_transaction_table([transaction], title="Transactions")
    output = StringIO()
    Console(file=output, width=135, color_system=None).print(table)

    for field in (
        transaction.description,
        transaction.source_account,
        transaction.category,
    ):
        assert field in output.getvalue()
    assert summary.expense == Decimal("48")
