"""Deterministic normalization of mapped CSV rows."""

from __future__ import annotations

import base64
import binascii
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any


class CsvTransactionDirection(str, Enum):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"


@dataclass(frozen=True, slots=True)
class CsvNormalizationDefaults:
    currency: str | None = None
    account_id: str | None = None
    category_id: str | None = None


@dataclass(frozen=True, slots=True)
class CsvTransactionDraft:
    transaction_date: date
    amount: Decimal
    direction: CsvTransactionDirection | None
    currency: str
    description: str
    counterparty: str | None
    external_id: str | None
    account_source_value: str | None
    category_source_value: str | None
    account_id: str | None
    category_id: str | None
    settled_amount: Decimal | None
    settled_currency: str | None
    executed_fx_rate: Decimal | None


@dataclass(frozen=True, slots=True)
class CsvNormalizationIssue:
    code: str
    message: str
    field: str


@dataclass(frozen=True, slots=True)
class CsvNormalizationResult:
    draft: CsvTransactionDraft | None
    issues: tuple[CsvNormalizationIssue, ...]


def _mapped_value(
    mapping: dict[str, Any], row: dict[str, Any], field: str
) -> str | None:
    rule = mapping.get(field)
    if not isinstance(rule, dict):
        return None
    columns: list[str]
    strategy = str(rule.get("strategy") or "")
    if strategy in {"first_non_placeholder", "combine"}:
        columns = [str(value) for value in rule.get("columns") or ()]
        if not columns:
            columns = [str(value) for value in rule.get("source_columns") or ()]
    elif rule.get("column"):
        columns = [str(rule["column"])]
    else:
        return None
    placeholders = {
        unicodedata.normalize("NFKC", str(value)).strip().casefold()
        for value in rule.get("placeholders") or ()
    }
    value_aliases = {
        unicodedata.normalize("NFKC", str(key)).strip().casefold(): str(value)
        for key, value in dict(rule.get("value_aliases") or {}).items()
    }
    if field in {"account", "category", "counterparty", "external_id", "description"}:
        placeholders.update({"/", "-", "--", "n/a", "null"})
    accepted: list[str] = []
    for column in columns:
        value = row.get(column)
        if value is None:
            continue
        normalized = unicodedata.normalize("NFKC", str(value)).strip()
        if normalized and normalized.casefold() not in placeholders:
            normalized = value_aliases.get(normalized.casefold(), normalized)
            if field == "external_id":
                normalized = _external_id_from_metadata(normalized)
            if field == "account" and rule.get("split_delimiter"):
                normalized = next(
                    (
                        part.strip()
                        for part in normalized.split(str(rule["split_delimiter"]))
                        if part.strip()
                    ),
                    normalized,
                )
            if strategy != "combine":
                return normalized
            accepted.append(normalized)
    if accepted:
        return " / ".join(accepted)
    default_value = rule.get("default_value")
    if default_value is not None:
        normalized_default = unicodedata.normalize(
            "NFKC",
            str(default_value),
        ).strip()
        if normalized_default:
            return normalized_default
    return None


def _external_id_from_metadata(value: str) -> str:
    """Extract an explicit id from base64 JSON, otherwise preserve the source value."""

    payload = decode_base64_json_metadata(value)
    if payload is None:
        return value
    external_id = payload.get("id")
    if isinstance(external_id, str) and external_id.strip():
        return external_id.strip()
    return value


def decode_base64_json_metadata(value: str) -> dict[str, Any] | None:
    """Decode bounded base64 JSON metadata without interpreting its contents."""

    if len(value) > 100_000:
        return None
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
        payload = json.loads(decoded)
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _parse_date(value: str | None, format_hint: str | None = None) -> date | None:
    if value is None:
        return None
    hint_formats = {
        "YYYY-MM-DD": "%Y-%m-%d",
        "YYYY/MM/DD": "%Y/%m/%d",
        "DD/MM/YYYY": "%d/%m/%Y",
        "MM/DD/YYYY": "%m/%d/%Y",
        "DD.MM.YYYY": "%d.%m.%Y",
        "MM.DD.YYYY": "%m.%d.%Y",
    }
    formats = (
        *((hint_formats.get(str(format_hint).upper()),) if format_hint else ()),
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d/%m/%Y",
        "%m/%d/%Y",
        "%d-%m-%Y",
        "%m-%d-%Y",
        "%d.%m.%Y",
        "%m.%d.%Y",
    )
    for format_string in formats:
        if format_string is None:
            continue
        try:
            return datetime.strptime(value[:10], format_string).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    return None


def _parse_decimal(
    value: str | None,
    decimal_separator: str | None = None,
) -> Decimal | None:
    if value is None:
        return None
    normalized = unicodedata.normalize("NFKC", value).strip()
    negative = normalized.startswith("(") and normalized.endswith(")")
    normalized = normalized.strip("()").replace(" ", "")
    if decimal_separator == ",":
        normalized = normalized.replace(".", "").replace(",", ".")
    elif decimal_separator == ".":
        normalized = normalized.replace(",", "")
    elif "," in normalized and "." in normalized:
        if normalized.rfind(",") > normalized.rfind("."):
            normalized = normalized.replace(".", "").replace(",", ".")
        else:
            normalized = normalized.replace(",", "")
    elif "," in normalized:
        fraction = normalized.rsplit(",", 1)[-1]
        normalized = (
            normalized.replace(".", "").replace(",", ".")
            if len(fraction) in {1, 2}
            else normalized.replace(",", "")
        )
    normalized = re.sub(r"[^0-9+\-.]", "", normalized)
    try:
        amount = Decimal(normalized)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def _mapped_amount(mapping: dict[str, Any], row: dict[str, Any]) -> Decimal | None:
    rule = mapping.get("amount")
    if not isinstance(rule, dict):
        return None
    if rule.get("mode") == "debit_credit":
        debit = _parse_decimal(
            str(row.get(rule.get("debit_column")))
            if row.get(rule.get("debit_column")) is not None
            else None,
            str(mapping.get("decimal_separator") or "") or None,
        )
        credit = _parse_decimal(
            str(row.get(rule.get("credit_column")))
            if row.get(rule.get("credit_column")) is not None
            else None,
            str(mapping.get("decimal_separator") or "") or None,
        )
        if debit is not None and debit != 0:
            return -abs(debit)
        if credit is not None:
            return abs(credit)
        return None
    amount = _parse_decimal(
        _mapped_value(mapping, row, "amount"),
        str(mapping.get("decimal_separator") or "") or None,
    )
    if amount is None:
        return None
    mode = str(rule.get("mode") or "signed")
    if mode == "absolute_with_direction":
        return abs(amount)
    if mode == "outflow_positive":
        return -abs(amount)
    if mode == "inflow_positive":
        return abs(amount)
    return amount


def _mapped_direction(
    mapping: dict[str, Any],
    row: dict[str, Any],
    signed_amount: Decimal,
) -> tuple[CsvTransactionDirection | None, CsvNormalizationIssue | None]:
    rule = mapping.get("direction")
    if not isinstance(rule, dict):
        return (
            CsvTransactionDirection.EXPENSE
            if signed_amount < 0
            else CsvTransactionDirection.INCOME,
            None,
        )
    source_value = _mapped_value(mapping, row, "direction")
    normalized_map = {
        unicodedata.normalize("NFKC", str(key)).strip().casefold(): str(value)
        for key, value in dict(rule.get("values") or {}).items()
    }
    mapped = normalized_map.get(source_value.casefold()) if source_value else None
    if mapped == CsvTransactionDirection.EXPENSE.value:
        return CsvTransactionDirection.EXPENSE, None
    if mapped == CsvTransactionDirection.INCOME.value:
        return CsvTransactionDirection.INCOME, None
    if mapped == CsvTransactionDirection.TRANSFER.value:
        return CsvTransactionDirection.TRANSFER, None
    if mapped == "neutral":
        return None, CsvNormalizationIssue(
            "neutral_transaction",
            "Neutral source transactions require an explicit user decision.",
            "direction",
        )
    if mapped == "exclude":
        return None, CsvNormalizationIssue(
            "excluded_source_direction",
            "This source direction is excluded by the validated schema plan.",
            "direction",
        )
    return None, CsvNormalizationIssue(
        "unknown_transaction_direction",
        "The source transaction direction is not covered by the schema plan.",
        "direction",
    )


def normalize_csv_row(
    mapping: dict[str, Any],
    raw_row: dict[str, Any],
    defaults: CsvNormalizationDefaults,
) -> CsvNormalizationResult:
    """Normalize one row without guessing required financial fields."""

    issues: list[CsvNormalizationIssue] = []
    transaction_date = _parse_date(
        _mapped_value(mapping, raw_row, "date"),
        str(mapping.get("date_format") or "") or None,
    )
    if transaction_date is None:
        issues.append(
            CsvNormalizationIssue(
                "invalid_date", "Transaction date is missing or invalid.", "date"
            )
        )
    signed_amount = _mapped_amount(mapping, raw_row)
    if signed_amount is None or signed_amount == 0:
        issues.append(
            CsvNormalizationIssue(
                "invalid_amount", "Transaction amount is missing or invalid.", "amount"
            )
        )
    direction = None
    if signed_amount is not None and signed_amount != 0:
        direction, direction_issue = _mapped_direction(mapping, raw_row, signed_amount)
        if direction_issue is not None:
            issues.append(direction_issue)
    source_currency = _mapped_value(mapping, raw_row, "currency")
    aliases = {
        str(key).strip().casefold(): str(value).upper()
        for key, value in dict(mapping.get("currency_aliases") or {}).items()
    }
    currency = (
        (aliases.get(source_currency.casefold()) if source_currency else None)
        or source_currency
        or str(mapping.get("default_currency") or defaults.currency or "")
    )
    currency = currency.upper()
    if len(currency) != 3:
        issues.append(
            CsvNormalizationIssue(
                "invalid_currency", "A three-letter currency is required.", "currency"
            )
        )
    elif mapping.get("currency_requires_confirmation") and not source_currency:
        issues.append(
            CsvNormalizationIssue(
                "currency_confirmation_required",
                "Confirm the currency because the source file does not provide one.",
                "currency",
            )
        )

    raw_settled_amount = _mapped_value(mapping, raw_row, "settled_amount")
    settled_amount = _parse_decimal(
        raw_settled_amount,
        str(mapping.get("decimal_separator") or "") or None,
    )
    if raw_settled_amount and (settled_amount is None or settled_amount == 0):
        issues.append(
            CsvNormalizationIssue(
                "invalid_settled_amount",
                "The actual settled amount is invalid.",
                "settled_amount",
            )
        )
        settled_amount = None
    elif settled_amount is not None:
        settled_amount = abs(settled_amount)

    raw_settled_currency = _mapped_value(mapping, raw_row, "settled_currency")
    settled_currency = (
        aliases.get(raw_settled_currency.casefold())
        if raw_settled_currency
        else None
    ) or raw_settled_currency
    if settled_currency:
        settled_currency = settled_currency.upper()
        if len(settled_currency) != 3:
            issues.append(
                CsvNormalizationIssue(
                    "invalid_settled_currency",
                    "A three-letter settled currency is required.",
                    "settled_currency",
                )
            )
            settled_currency = None

    raw_executed_fx_rate = _mapped_value(mapping, raw_row, "executed_fx_rate")
    executed_fx_rate = _parse_decimal(raw_executed_fx_rate)
    if raw_executed_fx_rate and (
        executed_fx_rate is None or executed_fx_rate <= 0
    ):
        issues.append(
            CsvNormalizationIssue(
                "invalid_executed_fx_rate",
                "The executed FX rate must be greater than zero.",
                "executed_fx_rate",
            )
        )
        executed_fx_rate = None
    fatal_issue_codes = {"invalid_date", "invalid_amount", "invalid_currency"}
    if any(issue.code in fatal_issue_codes for issue in issues):
        return CsvNormalizationResult(draft=None, issues=tuple(issues))

    assert transaction_date is not None
    assert signed_amount is not None
    return CsvNormalizationResult(
        draft=CsvTransactionDraft(
            transaction_date=transaction_date,
            amount=abs(signed_amount),
            direction=direction,
            currency=currency,
            description=_mapped_value(mapping, raw_row, "description") or "",
            counterparty=_mapped_value(mapping, raw_row, "counterparty"),
            external_id=_mapped_value(mapping, raw_row, "external_id"),
            account_source_value=_mapped_value(mapping, raw_row, "account"),
            category_source_value=_mapped_value(mapping, raw_row, "category"),
            account_id=defaults.account_id or mapping.get("default_account_id"),
            category_id=defaults.category_id or mapping.get("default_category_id"),
            settled_amount=settled_amount,
            settled_currency=settled_currency,
            executed_fx_rate=executed_fx_rate,
        ),
        issues=tuple(issues),
    )
