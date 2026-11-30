from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import StringIO

import pytest
from rich.console import Console

from vestry.cli.tui.widgets.tx_table import build_transaction_table
from vestry.domain.entities.transaction import Transaction, TransactionType


def transaction() -> Transaction:
    return Transaction(
        id="transaction",
        amount=Decimal("12.34"),
        currency="HKD",
        transaction_type=TransactionType.EXPENSE,
        date=date(2026, 11, 22),
        description="Coffee",
        journal_entry_id="entry",
        entry_kind="expense",
        source_account="Cash",
        category="Food",
    )


@pytest.mark.parametrize("field", ["description", "source_account", "category"])
@pytest.mark.parametrize("value", ["Shop [/]", "[red]Shop[/red]"])
def test_transaction_table_renders_data_as_literal_text(field: str, value: str) -> None:
    table, _ = build_transaction_table(
        [replace(transaction(), **{field: value})], title="Transactions"
    )
    output = StringIO()
    Console(file=output, width=180, color_system=None).print(table)

    assert value in output.getvalue()


def test_transaction_table_preserves_totals_and_amount_styles() -> None:
    expense = transaction()
    table, summary = build_transaction_table(
        [
            expense,
            replace(
                expense, transaction_type=TransactionType.INCOME, amount=Decimal("20")
            ),
            replace(
                expense, transaction_type=TransactionType.TRANSFER, amount=Decimal("5")
            ),
        ],
        title="Transactions",
    )
    console = Console(width=180, color_system="truecolor")
    segments = list(console.render(table, console.options))

    assert summary.expense == Decimal("12.34")
    assert summary.income == Decimal("20")
    assert summary.net == Decimal("7.66")
    assert summary.count == 3
    for amount, color in [
        ("12.34", "#ef4444"),
        ("20.00", "#22c55e"),
        ("5.00", "#a1a1aa"),
    ]:
        assert any(
            amount in segment.text
            and segment.style is not None
            and segment.style.color is not None
            and segment.style.color.name == color
            for segment in segments
        )
