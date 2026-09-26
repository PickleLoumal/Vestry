from __future__ import annotations

import base64
import json
from datetime import date
from decimal import Decimal

import pytest

from vestry.imports.normalization import (
    CsvNormalizationDefaults,
    CsvTransactionDirection,
    decode_base64_json_metadata,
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


def test_normalize_unsigned_amount_with_direction_and_description_rules() -> None:
    mapping = {
        "date": {"column": "交易时间"},
        "amount": {"column": "金额(元)", "mode": "absolute_with_direction"},
        "direction": {
            "column": "收/支",
            "values": {"收入": "income", "支出": "expense", "/": "neutral"},
        },
        "description": {
            "columns": ["备注", "商品", "交易对方"],
            "strategy": "first_non_placeholder",
            "placeholders": ["", "/", "-", "--"],
        },
        "default_currency": "CNY",
    }

    expense = normalize_csv_row(
        mapping,
        {
            "交易时间": "2026-07-01 19:17:16",
            "金额(元)": "¥24.90",
            "收/支": "支出",
            "备注": "/",
            "商品": "电竞蜂网咖",
            "交易对方": "美团平台商户",
        },
        CsvNormalizationDefaults(),
    )
    neutral = normalize_csv_row(
        mapping,
        {
            "交易时间": "2026-07-01 19:17:16",
            "金额(元)": "¥50.00",
            "收/支": "/",
            "备注": "/",
            "商品": "零钱提现",
            "交易对方": "/",
        },
        CsvNormalizationDefaults(),
    )

    assert expense.issues == ()
    assert expense.draft is not None
    assert expense.draft.amount == Decimal("24.90")
    assert expense.draft.direction is CsvTransactionDirection.EXPENSE
    assert expense.draft.description == "电竞蜂网咖"
    # Required structural fields stay available for the second-layer semantic
    # analyzer instead of being discarded with the unresolved direction.
    assert neutral.draft is not None
    assert neutral.draft.direction is None
    assert neutral.draft.amount == Decimal("50.00")
    assert [issue.code for issue in neutral.issues] == ["neutral_transaction"]


def test_normalize_transfer_direction_from_multilingual_source_values() -> None:
    mapping = {
        "date": {"column": "Date"},
        "amount": {"column": "Amount", "mode": "absolute_with_direction"},
        "direction": {
            "column": "Transaction type",
            "values": {"Transfer": "transfer", "轉賬": "transfer"},
        },
        "default_currency": "HKD",
    }

    for source_value in ("Transfer", "轉賬"):
        result = normalize_csv_row(
            mapping,
            {
                "Date": "2026-07-01",
                "Amount": "250",
                "Transaction type": source_value,
            },
            CsvNormalizationDefaults(),
        )

        assert result.issues == ()
        assert result.draft is not None
        assert result.draft.direction is CsvTransactionDirection.TRANSFER


def test_account_and_external_id_placeholders_are_not_imported_as_values() -> None:
    result = normalize_csv_row(
        {
            "date": {"column": "Date"},
            "amount": {"column": "Amount", "mode": "signed"},
            "account": {"column": "Account"},
            "external_id": {"column": "Reference"},
            "default_currency": "HKD",
        },
        {
            "Date": "2026-07-01",
            "Amount": "-10",
            "Account": "/",
            "Reference": "--",
        },
        CsvNormalizationDefaults(),
    )

    assert result.draft is not None
    assert result.draft.account_source_value is None
    assert result.draft.external_id is None


def test_hierarchical_category_columns_are_preserved_as_one_path() -> None:
    result = normalize_csv_row(
        {
            "date": {"column": "时间"},
            "amount": {"column": "金额", "mode": "signed"},
            "category": {
                "column": "一级分类",
                "source_columns": ["一级分类", "二级分类"],
                "strategy": "combine",
            },
            "default_currency": "CNY",
        },
        {
            "时间": "2026-07-01",
            "金额": "-19.41",
            "一级分类": "App 订阅",
            "二级分类": "影音娱乐",
        },
        CsvNormalizationDefaults(),
    )

    assert result.draft is not None
    assert result.draft.category_source_value == "App 订阅 / 影音娱乐"


def test_external_id_can_be_extracted_from_base64_json_metadata() -> None:
    metadata = base64.b64encode(
        json.dumps({"id": "cookie-row-42", "transferBillsId": []}).encode()
    ).decode()
    result = normalize_csv_row(
        {
            "date": {"column": "Date"},
            "amount": {"column": "Amount", "mode": "signed"},
            "external_id": {"column": "Other", "strategy": "identity"},
            "default_currency": "HKD",
        },
        {"Date": "2026-07-01", "Amount": "-10", "Other": metadata},
        CsvNormalizationDefaults(),
    )

    assert result.draft is not None
    assert result.draft.external_id == "cookie-row-42"


@pytest.mark.parametrize("opening,closing", [("[", "]"), ('{"x":', "}")])
def test_metadata_decoder_rejects_excessive_json_nesting(
    opening: str, closing: str
) -> None:
    payload = opening * 10_000 + "0" + closing * 10_000
    metadata = base64.b64encode(payload.encode()).decode()
    assert len(metadata) < 100_000

    assert decode_base64_json_metadata(metadata) is None


def test_external_id_preserves_source_when_metadata_is_too_deep() -> None:
    payload = '{"nested":' + "[" * 10_000 + "0" + "]" * 10_000 + "}"
    metadata = base64.b64encode(payload.encode()).decode()

    result = normalize_csv_row(
        {
            "date": {"column": "Date"},
            "amount": {"column": "Amount", "mode": "signed"},
            "external_id": {"column": "Other", "strategy": "identity"},
            "default_currency": "HKD",
        },
        {"Date": "2026-07-01", "Amount": "-10", "Other": metadata},
        CsvNormalizationDefaults(),
    )

    assert result.issues == ()
    assert result.draft is not None
    assert result.draft.external_id == metadata
    assert result.draft.amount == Decimal("10")


def test_source_transaction_identity_preserves_explicit_mapping_and_ambiguity():
    from vestry.imports.normalization import source_external_id

    row = {"交易订单号": "  payment-A  ", "商家订单号": "purchase-B"}
    assert source_external_id(row, {}) == "payment-A"
    assert (
        source_external_id(row, {"external_id": {"column": "商家订单号"}})
        == "purchase-B"
    )
    assert source_external_id(row, {"external_id": {"column": "Absent"}}) is None
    assert source_external_id({"交易订单号": "-"}, {}) is None
    assert source_external_id({"交易订单号": "A", "Transaction ID": "B"}, {}) is None


def test_alipay_transaction_id_is_inferred_and_normalized_without_merchant_id():
    from vestry.imports.analysis import infer_column_mapping
    from vestry.imports.parser import parse_csv

    profile = parse_csv(
        "Date,Amount,交易订单号,商家订单号\n2026-09-01,12.50,0012,0099\n".encode(),
        filename="payments.csv",
    )
    mapping = infer_column_mapping(profile)
    assert mapping["external_id"]["column"] == "交易订单号"
    result = normalize_csv_row(
        {**mapping, "currency": {"column": "Currency"}},
        {
            "Date": "2026-09-01",
            "Amount": "12.50",
            "Currency": "HKD",
            "交易订单号": "0012",
            "商家订单号": "0099",
        },
        CsvNormalizationDefaults(),
    )
    assert result.draft.external_id == "0012"
