"""Deterministic normalization of mapped CSV rows."""

from __future__ import annotations

import base64
import binascii
import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from vestry.ledger.currencies import supported_currency_codes

CURRENCY_PROVENANCE_CSV_COLUMN = "csv_column"
CURRENCY_PROVENANCE_CSV_AMOUNT = "csv_amount"
CURRENCY_PROVENANCE_FALLBACK = "fallback"
CURRENCY_PROVENANCE_ACCOUNT = "account"
CURRENCY_PROVENANCE_USER = "user"
CURRENCY_PROVENANCE_REVIEW = "review_resolution"

# Shared by header inference and source-identity comparisons. Merchant order IDs
# are deliberately excluded: one purchase can have several payment events.
EXTERNAL_ID_HEADERS = frozenset(
    {
        "id",
        "transactionid",
        "referenceid",
        "流水号",
        "流水號",
        "交易编号",
        "交易单号",
        "交易單號",
        "交易订单号",
        "交易訂單號",
    }
)


def source_external_id(
    row: Mapping[str, Any], mapping: Mapping[str, Any]
) -> str | None:
    """Read exact source identity, respecting an explicit mapping when present."""
    if "external_id" in mapping:
        return _mapped_value(mapping, row, "external_id")
    columns = [
        name
        for name in row
        if re.sub(r"[^\w]+", "", unicodedata.normalize("NFKC", name).casefold())
        in EXTERNAL_ID_HEADERS
    ]
    if len(columns) != 1:
        return None
    return _mapped_value({"external_id": {"column": columns[0]}}, row, "external_id")


_SUPPORTED_CURRENCY_CODES = frozenset(supported_currency_codes())
_AMOUNT_CURRENCY_SYMBOLS = {
    "HK$": "HKD",
    "CN¥": "CNY",
    "RMB": "CNY",
    "人民币": "CNY",
    "US$": "USD",
    "S$": "SGD",
    "A$": "AUD",
    "C$": "CAD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "₩": "KRW",
    "₽": "RUB",
}
_AMOUNT_CURRENCY_SYMBOLS_CASEFOLDED = {
    marker.casefold(): code for marker, code in _AMOUNT_CURRENCY_SYMBOLS.items()
}
_AMOUNT_CURRENCY_MARKER_PATTERN = re.compile(
    "|".join(
        re.escape(marker)
        for marker in sorted(_AMOUNT_CURRENCY_SYMBOLS, key=len, reverse=True)
    ),
    re.IGNORECASE,
)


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
    currency_provenance: str
    description: str
    counterparty: str | None
    external_id: str | None
    account_source_value: str | None
    category_source_value: str | None
    budget_tag: str | None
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


def currency_from_amount_text(value: object) -> str | None:
    """Extract one explicit ISO currency from an amount cell, if present."""

    normalized = unicodedata.normalize("NFKC", str(value or "")).strip()
    if not normalized:
        return None
    observed = {
        _AMOUNT_CURRENCY_SYMBOLS_CASEFOLDED[match.group(0).casefold()]
        for match in _AMOUNT_CURRENCY_MARKER_PATTERN.finditer(normalized)
    }
    observed.update(
        code
        for code in re.findall(r"(?<![A-Z])([A-Z]{3})(?![A-Z])", normalized.upper())
        if code in _SUPPORTED_CURRENCY_CODES
    )
    return next(iter(observed)) if len(observed) == 1 else None


def currency_from_mapped_column(
    mapping: dict[str, Any], row: dict[str, Any]
) -> str | None:
    """Return one supported currency explicitly present in a mapped CSV column."""

    rule = mapping.get("currency")
    if not isinstance(rule, dict):
        return None
    columns = [str(value) for value in rule.get("columns") or ()]
    if not columns:
        columns = [str(value) for value in rule.get("source_columns") or ()]
    if not columns and rule.get("column"):
        columns = [str(rule["column"])]
    placeholders = {
        unicodedata.normalize("NFKC", str(value)).strip().casefold()
        for value in rule.get("placeholders") or ()
    }
    placeholders.update({"/", "-", "--", "n/a", "null"})
    value_aliases = {
        unicodedata.normalize("NFKC", str(key)).strip().casefold(): str(value)
        for key, value in dict(rule.get("value_aliases") or {}).items()
    }
    currency_aliases = {
        unicodedata.normalize("NFKC", str(key)).strip().casefold(): str(value)
        for key, value in dict(mapping.get("currency_aliases") or {}).items()
    }
    observed: set[str] = set()
    for column in columns:
        raw_value = row.get(column)
        if raw_value is None:
            continue
        normalized = unicodedata.normalize("NFKC", str(raw_value)).strip()
        if not normalized or normalized.casefold() in placeholders:
            continue
        aliased = value_aliases.get(normalized.casefold(), normalized)
        aliased = currency_aliases.get(aliased.casefold(), aliased)
        currency = currency_from_amount_text(aliased)
        if currency is None:
            candidate = aliased.strip().upper()
            currency = candidate if candidate in _SUPPORTED_CURRENCY_CODES else None
        if currency is not None:
            observed.add(currency)
    return next(iter(observed)) if len(observed) == 1 else None


def _amount_values(mapping: dict[str, Any], row: dict[str, Any]) -> tuple[object, ...]:
    rule = mapping.get("amount")
    if not isinstance(rule, dict):
        return ()
    if rule.get("mode") == "debit_credit":
        return tuple(
            row.get(column)
            for column in (rule.get("debit_column"), rule.get("credit_column"))
            if column
        )
    columns = [
        *[str(value) for value in rule.get("columns") or ()],
        *[str(value) for value in rule.get("source_columns") or ()],
    ]
    if rule.get("column"):
        columns.append(str(rule["column"]))
    return tuple(row.get(column) for column in dict.fromkeys(columns))


def currency_from_amount_fields(
    mapping: dict[str, Any], row: dict[str, Any]
) -> str | None:
    """Extract a single explicit currency across mapped amount fields."""

    observed = {
        currency
        for value in _amount_values(mapping, row)
        if (currency := currency_from_amount_text(value)) is not None
    }
    return next(iter(observed)) if len(observed) == 1 else None


def amount_fields_have_currency_marker(
    mapping: dict[str, Any], row: dict[str, Any]
) -> bool:
    """Whether mapped amount text visibly carries currency information.

    Bare ``¥`` is intentionally only a marker here: analysis uses the file
    headers to disambiguate CNY from JPY before supplying ``default_currency``.
    """

    for value in _amount_values(mapping, row):
        normalized = unicodedata.normalize("NFKC", str(value or ""))
        if "¥" in normalized or currency_from_amount_text(normalized) is not None:
            return True
    return False


def explicit_currency_from_csv(
    mapping: dict[str, Any], row: dict[str, Any]
) -> str | None:
    """Return currency evidence carried by this CSV row itself."""

    source_currency = currency_from_mapped_column(mapping, row)
    if source_currency:
        return source_currency
    amount_currency = currency_from_amount_fields(mapping, row)
    if amount_currency is not None:
        return amount_currency
    if mapping.get(
        "currency_inference"
    ) == "unambiguous_amount_symbol" and amount_fields_have_currency_marker(
        mapping, row
    ):
        inferred = str(mapping.get("default_currency") or "").strip().upper()
        # Only bare yen needs file-level disambiguation. Other symbols/codes
        # were already extracted per row above; never spread (for example) a
        # USD marker from one row onto a different ambiguous ``¥`` row.
        return inferred if inferred in {"CNY", "JPY"} else None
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
    except (
        binascii.Error,
        UnicodeDecodeError,
        json.JSONDecodeError,
        ValueError,
        RecursionError,
    ):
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
    source_currency = currency_from_mapped_column(mapping, raw_row)
    explicit_currency = explicit_currency_from_csv(mapping, raw_row)
    currency = explicit_currency or str(
        mapping.get("default_currency") or defaults.currency or ""
    )
    currency = currency.upper()
    currency_provenance = (
        CURRENCY_PROVENANCE_CSV_COLUMN
        if source_currency
        else (
            CURRENCY_PROVENANCE_CSV_AMOUNT
            if explicit_currency is not None
            else CURRENCY_PROVENANCE_FALLBACK
        )
    )
    if len(currency) != 3:
        issues.append(
            CsvNormalizationIssue(
                "invalid_currency", "A three-letter currency is required.", "currency"
            )
        )
    elif (
        mapping.get("currency_requires_confirmation")
        and currency_provenance == CURRENCY_PROVENANCE_FALLBACK
    ):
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

    aliases = {
        str(key).strip().casefold(): str(value).upper()
        for key, value in dict(mapping.get("currency_aliases") or {}).items()
    }
    raw_settled_currency = _mapped_value(mapping, raw_row, "settled_currency")
    settled_currency = (
        aliases.get(raw_settled_currency.casefold()) if raw_settled_currency else None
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
    if raw_executed_fx_rate and (executed_fx_rate is None or executed_fx_rate <= 0):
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
            currency_provenance=currency_provenance,
            description=_mapped_value(mapping, raw_row, "description") or "",
            counterparty=_mapped_value(mapping, raw_row, "counterparty"),
            external_id=source_external_id(raw_row, mapping),
            account_source_value=_mapped_value(mapping, raw_row, "account"),
            category_source_value=_mapped_value(mapping, raw_row, "category"),
            budget_tag=_mapped_value(mapping, raw_row, "tags_source"),
            account_id=defaults.account_id or mapping.get("default_account_id"),
            category_id=defaults.category_id or mapping.get("default_category_id"),
            settled_amount=settled_amount,
            settled_currency=settled_currency,
            executed_fx_rate=executed_fx_rate,
        ),
        issues=tuple(issues),
    )
