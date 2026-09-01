"""Deterministic ledger-write prechecks for CSV import rows.

Mirrors the pure-data validations the journal write model enforces at commit
time (``vestry.application.services.journal.Money``) so blocking problems
surface as row issues during review instead of failing the background import.
Context-dependent rejections (missing categories, FX rate races, …) are
handled by per-row failure isolation in the commit loop.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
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


@dataclass(frozen=True, slots=True)
class LedgerRejectionClassification:
    """Stable Review routing metadata for one failed Ledger write."""

    reason_code: str
    field: str
    owner: str


_UNKNOWN_LEDGER_REJECTION = LedgerRejectionClassification(
    reason_code="ledger_rejected_unknown",
    field="commit",
    owner="ledger_precision",
)

_LEDGER_REJECTION_MESSAGES: dict[str, str] = {
    "missing_historical_fx_rate": (
        "Add the missing historical exchange rate, then approve again."
    ),
    "executed_fx_rate_required": (
        "Enter the exchange rate used for this transfer, then approve again."
    ),
    "exact_settlement_required": (
        "Enter the amount and currency actually received, then approve again."
    ),
    "same_currency_transfer_amount_mismatch": (
        "Make the sent and received amounts equal, then approve again."
    ),
    "destination_account_required": (
        "Choose a destination account, then approve again."
    ),
    "same_transfer_account": (
        "Choose different source and destination accounts, then approve again."
    ),
    "source_account_required": "Choose a source account, then approve again.",
    "account_not_found": "Choose an account that still exists, then approve again.",
    "account_not_writable": (
        "Choose an account that accepts this transaction, then approve again."
    ),
    "category_type_mismatch": (
        "Choose a category matching the transaction type, then approve again."
    ),
    "category_not_found": "Choose a category that still exists, then approve again.",
    "invalid_category_reference": "Choose a valid category, then approve again.",
    "invalid_transaction_type": (
        "Choose a supported transaction type, then approve again."
    ),
    "account_currency_mismatch": (
        "Use the account's posting currency, then approve again."
    ),
    "invalid_currency": "Choose a supported currency, then approve again.",
    "amount_precision": (
        "Adjust the amount to the currency's supported precision, then approve again."
    ),
    "ledger_integrity_conflict": (
        "This row conflicts with existing ledger data. "
        "Refresh the import and try again."
    ),
    "ledger_rejected_unknown": (
        "The ledger could not post this transaction. Try again; if it still fails, "
        "contact support."
    ),
}


def classify_ledger_rejection(
    error: BaseException | str,
) -> LedgerRejectionClassification:
    """Classify a write failure without depending on mutable display prose.

    The writer currently exposes domain failures as exceptions/messages.  This
    ordered mapping converts those known contracts to stable reason codes and
    their real Review owner.  Unknown infrastructure/database failures remain
    owned by Ledger/Precision and are never guessed into another domain.
    """

    detail = str(error).strip()
    normalized = " ".join(detail.casefold().split())
    exception_names = (
        {item.__name__ for item in type(error).__mro__}
        if isinstance(error, BaseException)
        else set()
    )

    if "MissingFxRatesError" in exception_names or "missing fx rate" in normalized:
        return LedgerRejectionClassification(
            reason_code="missing_historical_fx_rate",
            field="executed_fx_rate",
            owner="fx_settlement",
        )
    if "executed_fx_rate is required" in normalized:
        return LedgerRejectionClassification(
            reason_code="executed_fx_rate_required",
            field="executed_fx_rate",
            owner="fx_settlement",
        )
    if any(
        phrase in normalized
        for phrase in (
            "requires the actual received amount",
            "requires explicit settlement fields",
            "settled_amount and settled_currency are required",
            "settled_money is required",
        )
    ):
        return LedgerRejectionClassification(
            reason_code="exact_settlement_required",
            field="settled_amount",
            owner="fx_settlement",
        )
    if "received amount must equal the sent amount" in normalized:
        return LedgerRejectionClassification(
            reason_code="same_currency_transfer_amount_mismatch",
            field="settled_amount",
            owner="transfer_relationship",
        )
    if "source_account_id and destination_account_id are required" in normalized:
        return LedgerRejectionClassification(
            reason_code="destination_account_required",
            field="counter_account",
            owner="transfer_relationship",
        )
    if "transfer source and destination must be different" in normalized:
        return LedgerRejectionClassification(
            reason_code="same_transfer_account",
            field="counter_account",
            owner="transfer_relationship",
        )
    if "source_account_id is required" in normalized:
        return LedgerRejectionClassification(
            reason_code="source_account_required",
            field="account",
            owner="source_account_currency",
        )
    if "account not found" in normalized:
        return LedgerRejectionClassification(
            reason_code="account_not_found",
            field="account",
            owner="source_account_currency",
        )
    if any(
        phrase in normalized
        for phrase in (
            "system accounts cannot be used",
            "goal savings accounts must be moved",
            "goal savings accounts only support transfers",
        )
    ):
        return LedgerRejectionClassification(
            reason_code="account_not_writable",
            field="account",
            owner="source_account_currency",
        )
    if "leaf category" in normalized:
        return LedgerRejectionClassification(
            reason_code="category_not_leaf",
            field="category",
            owner="category",
        )
    if "category type does not match transaction type" in normalized:
        return LedgerRejectionClassification(
            reason_code="category_type_mismatch",
            field="category",
            owner="category",
        )
    if "category not found" in normalized:
        return LedgerRejectionClassification(
            reason_code="category_not_found",
            field="category",
            owner="category",
        )
    if "category_id must be a valid uuid" in normalized:
        return LedgerRejectionClassification(
            reason_code="invalid_category_reference",
            field="category",
            owner="category",
        )
    if "unsupported entry_kind" in normalized:
        return LedgerRejectionClassification(
            reason_code="invalid_transaction_type",
            field="transaction_type",
            owner="type_semantic",
        )
    if any(
        phrase in normalized
        for phrase in (
            "posting currency must match the account default currency",
            "missing default currency for account",
        )
    ):
        return LedgerRejectionClassification(
            reason_code="account_currency_mismatch",
            field="currency",
            owner="source_account_currency",
        )
    if any(
        phrase in normalized
        for phrase in (
            "currency code must be",
            "unsupported currency code",
        )
    ):
        return LedgerRejectionClassification(
            reason_code="invalid_currency",
            field="currency",
            owner="source_account_currency",
        )
    if any(
        phrase in normalized
        for phrase in (
            "minor units",
            "amount must be finite",
            "amount is outside the supported range",
        )
    ):
        return LedgerRejectionClassification(
            reason_code="amount_precision",
            field="amount",
            owner="ledger_precision",
        )
    if "IntegrityError" in exception_names:
        return LedgerRejectionClassification(
            reason_code="ledger_integrity_conflict",
            field="commit",
            owner="ledger_precision",
        )
    return _UNKNOWN_LEDGER_REJECTION


def ledger_rejected_issue(error: BaseException | str) -> dict[str, Any]:
    classification = classify_ledger_rejection(error)
    detail = _LEDGER_REJECTION_MESSAGES[classification.reason_code]
    return {
        "code": LEDGER_REJECTED_CODE,
        "message": f"Import failed for this row: {detail}",
        "field": classification.field,
        "reason_code": classification.reason_code,
        "owner": classification.owner,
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
    "LedgerRejectionClassification",
    "apply_ledger_precheck",
    "classify_ledger_rejection",
    "ledger_precheck_issues",
    "ledger_rejected_issue",
    "refresh_ledger_precheck_issues",
]
