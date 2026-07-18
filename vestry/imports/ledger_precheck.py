"""Deterministic ledger-write prechecks for CSV import rows.

Mirrors the pure-data validations the journal write model enforces at commit
time (``vestry.application.services.journal.Money``) so blocking problems
surface as row issues during review instead of failing the background import.
Context-dependent rejections (missing categories, FX rate races, …) are
handled by per-row failure isolation in the commit loop.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.imports.contracts import CsvImportRow
from vestry.ledger.currencies import (
    currency_minor_units,
    is_supported_currency,
)

LEDGER_REJECTED_CODE = "ledger_rejected"

LEDGER_PRECHECK_CODES = frozenset(
    {
        "unsupported_currency",
        "amount_precision",
        LEDGER_REJECTED_CODE,
    }
)

_AMOUNT_FIELDS: tuple[tuple[str, str, str], ...] = (
    # (amount key, currency key, issue field)
    ("amount", "currency", "amount"),
    ("settled_amount", "settled_currency", "settled_amount"),
    ("original_amount", "original_currency", "amount"),
)


def ledger_rejected_issue(message: str) -> dict[str, Any]:
    detail = message.strip() or "The ledger could not post this transaction."
    return {
        "code": LEDGER_REJECTED_CODE,
        "message": f"Import failed for this row: {detail} Fix it and approve again.",
        "field": "commit",
    }


def _pair_issues(
    raw_amount: Any,
    raw_currency: Any,
    *,
    field: str,
    currency_field: str,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    currency = str(raw_currency or "").strip().upper()
    if currency and not is_supported_currency(currency):
        issues.append(
            {
                "code": "unsupported_currency",
                "message": (
                    f"{currency} is not a supported ISO 4217 currency. "
                    "Choose the correct currency for this row."
                ),
                "field": currency_field,
            }
        )
        return issues
    if raw_amount is None or not currency:
        return issues
    try:
        amount = Decimal(str(raw_amount))
    except (InvalidOperation, ValueError):
        return issues
    if not amount.is_finite():
        issues.append(
            {
                "code": "amount_precision",
                "message": "The amount must be a finite number.",
                "field": field,
            }
        )
        return issues
    units = currency_minor_units(currency)
    quantum = Decimal(1).scaleb(-units)
    try:
        quantized = amount.quantize(quantum)
    except InvalidOperation:
        issues.append(
            {
                "code": "amount_precision",
                "message": "The amount is outside the supported range.",
                "field": field,
            }
        )
        return issues
    if quantized != amount:
        issues.append(
            {
                "code": "amount_precision",
                "message": (
                    f"{currency} supports {units} decimal place"
                    f"{'' if units == 1 else 's'}, but this row has "
                    f"{amount}. Adjust the amount or currency."
                ),
                "field": field,
            }
        )
    return issues


def ledger_precheck_issues(data: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """Pure-data issues that would make the ledger reject this row."""

    issues: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for amount_key, currency_key, field in _AMOUNT_FIELDS:
        for issue in _pair_issues(
            data.get(amount_key),
            data.get(currency_key),
            field=field,
            currency_field=currency_key if currency_key != "currency" else "currency",
        ):
            key = (str(issue["code"]), str(issue["message"]))
            if key in seen:
                continue
            seen.add(key)
            issues.append(issue)
    return tuple(issues)


def refresh_ledger_precheck_issues(row: CsvImportRow) -> CsvImportRow:
    """Recompute precheck issues after an edit, dropping stale ones."""

    kept = tuple(
        issue
        for issue in row.issues
        if not isinstance(issue, dict)
        or issue.get("code") not in LEDGER_PRECHECK_CODES
    )
    fresh = ledger_precheck_issues(row.normalized_data)
    if kept == row.issues and not fresh:
        return row
    return replace(row, issues=(*kept, *fresh))


def apply_ledger_precheck(
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
) -> tuple[list[CsvImportRow], int]:
    """Attach precheck issues to rows that the ledger would reject.

    Decisions are never touched: an issue keeps the row in "to review"
    (row readiness) which is the single import gate. ``blocked`` counts the
    included rows that picked up a precheck blocker.
    """

    output: list[CsvImportRow] = []
    blocked = 0
    for row in rows:
        if row.decision == "exclude" or row.transaction_id is not None:
            output.append(row)
            continue
        refreshed = refresh_ledger_precheck_issues(row)
        has_blocker = any(
            isinstance(issue, dict)
            and issue.get("code") in LEDGER_PRECHECK_CODES
            and issue.get("code") != LEDGER_REJECTED_CODE
            for issue in refreshed.issues
        )
        if has_blocker:
            blocked += 1
        output.append(refreshed)
    return output, blocked


__all__ = [
    "LEDGER_PRECHECK_CODES",
    "LEDGER_REJECTED_CODE",
    "apply_ledger_precheck",
    "ledger_precheck_issues",
    "ledger_rejected_issue",
    "refresh_ledger_precheck_issues",
]
