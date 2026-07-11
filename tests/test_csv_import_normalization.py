from __future__ import annotations

from datetime import date
from decimal import Decimal

from vestry.imports.normalization import (
    CsvNormalizationDefaults,
    CsvTransactionDirection,
    normalize_csv_row,
)


def test_normalize_signed_expense_into_a_canonical_transaction_draft() -> None:
    mapping = {
        "date": {"column": "Date"},
        "description": {"column": "Details"},
        "amount": {"column": "Amount", "mode": "signed"},
        "currency": {"column": "Currency"},
        "external_id": {"column": "Transaction ID"},
        "account": {"column": "Account"},
        "category": {"column": "Category"},
    }
    raw_row = {
        "Date": "2026-07-01",
        "Details": "  Coffee shop  ",
        "Amount": "-42.50",
        "Currency": "hkd",
        "Transaction ID": " bank-42 ",
        "Account": " 中银信用卡 ",
        "Category": " 餐饮 ",
    }

    result = normalize_csv_row(
        mapping,
        raw_row,
        CsvNormalizationDefaults(),
    )

    assert result.issues == ()
    assert result.draft is not None
    assert result.draft.transaction_date == date(2026, 7, 1)
    assert result.draft.amount == Decimal("42.50")
    assert result.draft.direction is CsvTransactionDirection.EXPENSE
    assert result.draft.currency == "HKD"
    assert result.draft.description == "Coffee shop"
    assert result.draft.external_id == "bank-42"
    assert result.draft.account_source_value == "中银信用卡"
    assert result.draft.category_source_value == "餐饮"


def test_normalize_localized_decimal_currency_alias_and_outflow_direction() -> None:
    mapping = {
        "date": {"column": "Datum"},
        "amount": {"column": "Betrag", "mode": "outflow_positive"},
        "currency": {"column": "Währung"},
        "decimal_separator": ",",
        "currency_aliases": {"港币": "HKD"},
    }

    result = normalize_csv_row(
        mapping,
        {
            "Datum": "31.07.2026",
            "Betrag": "1.234,56",
            "Währung": "港币",
        },
        CsvNormalizationDefaults(),
    )

    assert result.issues == ()
    assert result.draft is not None
    assert result.draft.transaction_date == date(2026, 7, 31)
    assert result.draft.amount == Decimal("1234.56")
    assert result.draft.direction is CsvTransactionDirection.EXPENSE
    assert result.draft.currency == "HKD"
