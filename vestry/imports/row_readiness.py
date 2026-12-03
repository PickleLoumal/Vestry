"""Server-authoritative row readiness (Status checklist + Include gate).

Single source of truth for "is this row ready": the row response exposes the
computed structure (``complete`` / ``blockers`` / ``checklist``) and the
frontend only renders it. Judgments are driven by issue *codes* — reconcile
(``vestry.imports.reconcile``) keeps those codes fresh after every edit, so no
message-text heuristics are needed anywhere.
"""

from __future__ import annotations

from typing import Any

from vestry.application.services.transaction_semantics import requires_budget_tag
from vestry.imports.contracts import CsvImportRow
from vestry.imports.review_capabilities import (
    CSV_REVIEW_CAPABILITY_REGISTRY,
    ReviewCapabilityId,
)
from vestry.imports.review_signal_contracts import CSV_READINESS_BLOCKER_CODES as READINESS_BLOCKER_CODES
from vestry.ledger.tag_query import extract_business_tag_from_stored

_VALID_TYPES = frozenset({"expense", "income", "transfer"})

REVIEW_ISSUE_CODES = CSV_REVIEW_CAPABILITY_REGISTRY.supported_issue_codes

_DATE_ISSUE_CODES = frozenset({"invalid_date"})
_AMOUNT_ISSUE_CODES = frozenset({"invalid_amount", "amount_precision"})
_CURRENCY_ISSUE_CODES = frozenset(
    {
        "invalid_currency",
        "currency_confirmation_required",
        "unsupported_currency",
    }
)
_ACCOUNT_ISSUE_CODES = frozenset(
    {
        "unresolved_account",
        "unresolved_account_currency",
        "unapproved_account",
    }
)
_DESTINATION_ISSUE_CODES = frozenset(
    {
        "unapproved_counter_account",
        "same_transfer_account",
    }
)
_TYPE_ISSUE_CODES = CSV_REVIEW_CAPABILITY_REGISTRY.issue_codes_for(
    ReviewCapabilityId.TYPE_SEMANTIC
)
_CATEGORY_ISSUE_CODES = CSV_REVIEW_CAPABILITY_REGISTRY.issue_codes_for(
    ReviewCapabilityId.CATEGORY
)
FX_ISSUE_CODES = CSV_REVIEW_CAPABILITY_REGISTRY.issue_codes_for(
    ReviewCapabilityId.FX_SETTLEMENT
)
_LEDGER_ISSUE_CODES = CSV_REVIEW_CAPABILITY_REGISTRY.blocker_codes_for(
    ReviewCapabilityId.LEDGER_PRECISION
)
_DUPLICATE_ISSUE_CODES = CSV_REVIEW_CAPABILITY_REGISTRY.issue_codes_for(
    ReviewCapabilityId.DUPLICATE
)

_CLAIMED_ISSUE_CODES = (
    _DATE_ISSUE_CODES
    | _AMOUNT_ISSUE_CODES
    | _CURRENCY_ISSUE_CODES
    | _ACCOUNT_ISSUE_CODES
    | _DESTINATION_ISSUE_CODES
    | _TYPE_ISSUE_CODES
    | _CATEGORY_ISSUE_CODES
    | FX_ISSUE_CODES
    | _LEDGER_ISSUE_CODES
    | _DUPLICATE_ISSUE_CODES
)


def _issue_code(issue: Any) -> str:
    if isinstance(issue, dict):
        return str(issue.get("code") or "")
    return ""


def _issue_field(issue: Any) -> str:
    if isinstance(issue, dict):
        return str(issue.get("field") or "")
    return ""


def _entity_identity(entity: dict[str, Any] | None) -> str | None:
    if not isinstance(entity, dict):
        return None
    entity_id = entity.get("id")
    if entity_id:
        return f"id:{entity_id}"
    path = entity.get("path")
    name = ""
    if isinstance(path, list) and path:
        name = str(path[-1])
    elif entity.get("name"):
        name = str(entity["name"])
    return f"name:{name}".casefold()


def _entity_can_commit(
    entity: dict[str, Any] | None,
    matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> bool:
    if not isinstance(entity, dict):
        return False
    if entity.get("id"):
        return True
    path = entity.get("path")
    label = ""
    if isinstance(path, list) and path:
        label = str(path[-1])
    elif entity.get("name"):
        label = str(entity["name"])
    if not label:
        return False
    target = label.casefold()
    for match in matches:
        if match.get("resolution") != "create":
            continue
        match_path = match.get("path")
        if isinstance(match_path, list) and match_path:
            match_label = str(match_path[-1])
        else:
            match_label = str(
                match.get("entity_name") or match.get("source_value") or ""
            )
        if match_label.casefold() == target:
            return True
    return False


def _duplicate_status(row: CsvImportRow) -> str:
    if not isinstance(row.duplicate, dict):
        return "none"
    status = str(row.duplicate.get("status") or "possible")
    if status not in {"exact", "possible"}:
        return "possible"
    return status


_DUPLICATE_DECISIONS = frozenset({"not_duplicate", "confirmed_duplicate"})


def _match_duplicate_decision(value: Any) -> str:
    decision = str(value or "none")
    return decision if decision in _DUPLICATE_DECISIONS else "none"


def rollup_duplicate_decision(duplicate: dict[str, Any]) -> str:
    """Derive the row-level decision from per-match decisions.

    - any ``confirmed_duplicate`` ⇒ row is a duplicate
    - every match ``not_duplicate`` ⇒ row kept
    - otherwise still pending (``none``)
    Legacy row-level ``decision`` is used when matches carry no per-match flags.
    """

    raw_matches = duplicate.get("matches")
    matches = (
        [item for item in raw_matches if isinstance(item, dict)]
        if isinstance(raw_matches, list)
        else []
    )
    if matches:
        decisions = [
            _match_duplicate_decision(item.get("decision")) for item in matches
        ]
        if any(item == "confirmed_duplicate" for item in decisions):
            return "confirmed_duplicate"
        if all(item == "not_duplicate" for item in decisions):
            return "not_duplicate"
        if any(item != "none" for item in decisions):
            return "none"
    return _match_duplicate_decision(duplicate.get("decision"))


def duplicate_decision(row: CsvImportRow) -> str:
    """The user's explicit duplicate decision for this row, if any.

    Prefers the rollup of per-match decisions when matches are present so a
    multi-match Related row stays pending until every match is resolved (or
    any match is confirmed as a duplicate).
    """

    if not isinstance(row.duplicate, dict):
        return "none"
    decision = rollup_duplicate_decision(row.duplicate)
    if decision not in _DUPLICATE_DECISIONS:
        return "none"
    return decision


def compute_row_readiness(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Return ``{complete, blockers, checklist}`` for one row.

    ``blockers`` are the hard Include gates; ``checklist`` is the Status ring.
    Both are derived from row data + issue codes only (no message text).
    """

    normalized = row.normalized_data
    date = normalized.get("date")
    amount = normalized.get("amount")
    currency = normalized.get("currency")
    account = normalized.get("account")
    account = account if isinstance(account, dict) else None
    counter_account = normalized.get("counter_account")
    counter_account = counter_account if isinstance(counter_account, dict) else None
    category = normalized.get("category")
    category = category if isinstance(category, dict) else None
    transaction_type = normalized.get("transaction_type")

    codes = {_issue_code(issue) for issue in row.issues} - {""}
    has_unresolved_destination = any(
        _issue_code(issue) == "unresolved_account"
        and _issue_field(issue) == "counter_account"
        for issue in row.issues
    )
    has_unresolved_account_issue = any(
        _issue_code(issue) in _ACCOUNT_ISSUE_CODES
        and not (
            _issue_code(issue) == "unresolved_account"
            and _issue_field(issue) == "counter_account"
        )
        for issue in row.issues
    )

    date_done = bool(date) and not (codes & _DATE_ISSUE_CODES)
    amount_done = (
        amount is not None and amount != 0 and not (codes & _AMOUNT_ISSUE_CODES)
    )
    currency_done = bool(currency) and not (codes & _CURRENCY_ISSUE_CODES)
    account_done = (
        _entity_can_commit(account, account_matches)
        and not has_unresolved_account_issue
    )
    type_done = (
        isinstance(transaction_type, str)
        and transaction_type in _VALID_TYPES
        and not (codes & _TYPE_ISSUE_CODES)
    )
    is_transfer = transaction_type == "transfer"
    category_type = (
        str(category.get("type") or category.get("category_type") or "").strip()
        if category
        else ""
    )
    category_type_matches = not (
        transaction_type in {"expense", "income"}
        and category_type in {"expense", "income"}
        and category_type != transaction_type
    )

    checklist: list[dict[str, Any]] = [
        {"id": "date", "label": "Date", "done": date_done},
        {"id": "amount", "label": "Amount", "done": amount_done},
        {"id": "currency", "label": "Currency", "done": currency_done},
        {"id": "account", "label": "Account", "done": account_done},
        {"id": "type", "label": "Type", "done": type_done},
    ]

    destination_resolved = _entity_can_commit(counter_account, account_matches)
    distinct_destination = destination_resolved and _entity_identity(
        account
    ) != _entity_identity(counter_account)
    if is_transfer:
        checklist.append(
            {
                "id": "destination",
                "label": "Destination",
                "done": (
                    distinct_destination
                    and not (codes & _DESTINATION_ISSUE_CODES)
                    and not has_unresolved_destination
                ),
            }
        )
    else:
        # Merchant CSVs often have no category column — still required here.
        # ``missing_category`` (reconcile) is the issue that surfaces Review text.
        checklist.append(
            {
                "id": "category",
                "label": "Category",
                "done": (
                    bool(category and category.get("name"))
                    and category_type_matches
                    and not (codes & _CATEGORY_ISSUE_CODES)
                ),
            }
        )

    needs_budget_tag = requires_budget_tag(transaction_type)
    has_budget_tag = extract_business_tag_from_stored(normalized.get("tags")) is not None
    if needs_budget_tag:
        checklist.append({"id": "budget_tag", "label": "Budget tag", "done": has_budget_tag})

    has_fx_issue = bool(codes & FX_ISSUE_CODES)
    if has_fx_issue:
        checklist.append({"id": "fx", "label": "FX settlement", "done": False})

    has_ledger_issue = bool(codes & _LEDGER_ISSUE_CODES)
    if has_ledger_issue:
        checklist.append({"id": "ledger", "label": "Import error", "done": False})

    other_issue_count = sum(
        1
        for issue in row.issues
        if _issue_code(issue) not in _CLAIMED_ISSUE_CODES
    )
    duplicate_status = _duplicate_status(row)
    has_duplicate_signal = duplicate_status != "none" or bool(
        codes & _DUPLICATE_ISSUE_CODES
    )
    # A duplicate signal stays pending until the user records a decision
    # (not_duplicate / confirmed_duplicate); the detection itself is kept.
    duplicate_pending = has_duplicate_signal and duplicate_decision(row) == "none"
    if other_issue_count > 0 or has_duplicate_signal:
        checklist.append(
            {
                "id": "issues",
                "label": (
                    "Duplicate check" if other_issue_count == 0 else "Clear issues"
                ),
                "done": other_issue_count == 0 and not duplicate_pending,
            }
        )

    blockers: list[dict[str, str]] = []
    if not date:
        blockers.append({"code": "missing_date", "label": "date"})
    if amount is None or amount == 0:
        blockers.append({"code": "missing_amount", "label": "non-zero amount"})
    if not currency:
        blockers.append({"code": "missing_currency", "label": "currency"})
    if not _entity_can_commit(account, account_matches):
        blockers.append({"code": "unresolved_account", "label": "resolved account"})
    if not isinstance(transaction_type, str) or transaction_type not in _VALID_TYPES:
        blockers.append(
            {"code": "invalid_transaction_type", "label": "valid transaction type"}
        )
    if is_transfer:
        if not destination_resolved:
            blockers.append(
                {
                    "code": "unresolved_destination_account",
                    "label": "resolved destination account",
                }
            )
        elif not distinct_destination:
            blockers.append(
                {
                    "code": "same_transfer_account",
                    "label": "a different destination account",
                }
            )
    elif not (category and category.get("name")):
        blockers.append({"code": "missing_category", "label": "a category"})
    elif not category_type_matches:
        blockers.append(
            {
                "code": "category_type_mismatch",
                "label": f"an {transaction_type} category",
            }
        )
    if needs_budget_tag and not has_budget_tag:
        blockers.append({"code": "missing_budget_tag", "label": "a budget tag"})
    if has_fx_issue:
        blockers.append(
            {"code": "fx_settlement", "label": "valid FX settlement details"}
        )
    if has_ledger_issue:
        blockers.append({"code": "ledger_rejected", "label": "a resolved import error"})

    complete = all(item["done"] for item in checklist)
    return {"complete": complete, "blockers": blockers, "checklist": checklist}


def row_readiness_complete(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> bool:
    """Return True when the Status checklist is fully satisfied."""

    return bool(compute_row_readiness(row, account_matches=account_matches)["complete"])


def row_needs_status_review(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> bool:
    """To-review predicate — the strict and only import gate.

    Excluded rows are done. Every other row needs review exactly while its
    Status checklist is incomplete. Include/exclude is an action, never a
    review state: a row with open issues stays included and blocks approve
    until the issues are fixed or the row is excluded.
    """
    if row.decision == "exclude":
        return False
    return not row_readiness_complete(row, account_matches=account_matches)


def count_rows_to_review(
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> int:
    return sum(
        1
        for row in rows
        if row_needs_status_review(row, account_matches=account_matches)
    )


__all__ = [
    "FX_ISSUE_CODES",
    "READINESS_BLOCKER_CODES",
    "REVIEW_ISSUE_CODES",
    "compute_row_readiness",
    "count_rows_to_review",
    "duplicate_decision",
    "rollup_duplicate_decision",
    "row_needs_status_review",
    "row_readiness_complete",
]
