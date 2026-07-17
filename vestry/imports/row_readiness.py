"""Row readiness checklist — keep in sync with frontend rowReadiness.ts."""

from __future__ import annotations

import re
from typing import Any

from vestry.imports.contracts import CsvImportRow

_FX_ISSUE_RE = re.compile(
    r"Historical FX is unavailable|cross-currency transfer needs|"
    r"settled amount is invalid|settled currency|executed FX rate",
    re.IGNORECASE,
)
_CATEGORY_ISSUE_RE = re.compile(r"categor", re.IGNORECASE)
_LEAF_CATEGORY_RE = re.compile(r"leaf category", re.IGNORECASE)
_DUPLICATE_ISSUE_RE = re.compile(r"match|duplicate", re.IGNORECASE)
_LEDGER_REJECTED_RE = re.compile(r"Import failed for this row", re.IGNORECASE)
_VALID_TYPES = frozenset({"expense", "income", "transfer"})


def _issue_text(issue: Any) -> str:
    if isinstance(issue, dict):
        return str(issue.get("message") or issue.get("code") or "")
    return str(issue)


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


def _category_satisfied(row: CsvImportRow) -> bool:
    category = row.normalized_data.get("category")
    if not isinstance(category, dict) or not category.get("name"):
        return False
    return not any(_LEAF_CATEGORY_RE.search(_issue_text(issue)) for issue in row.issues)


def _duplicate_status(row: CsvImportRow) -> str:
    if not isinstance(row.duplicate, dict):
        return "none"
    status = str(row.duplicate.get("status") or "possible")
    if status not in {"exact", "possible"}:
        return "possible"
    return status


def row_readiness_complete(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> bool:
    """Return True when the Status checklist is fully satisfied."""
    normalized = row.normalized_data
    date = normalized.get("date")
    amount = normalized.get("amount")
    currency = normalized.get("currency")
    account = normalized.get("account")
    counter_account = normalized.get("counter_account")
    transaction_type = normalized.get("transaction_type")
    issue_texts = [_issue_text(issue) for issue in row.issues]

    if not date:
        return False
    if amount is None or amount == 0:
        return False
    if not currency:
        return False
    if not _entity_can_commit(account if isinstance(account, dict) else None, account_matches):
        return False
    if not isinstance(transaction_type, str) or transaction_type not in _VALID_TYPES:
        return False

    if transaction_type == "transfer":
        counter = counter_account if isinstance(counter_account, dict) else None
        if not _entity_can_commit(counter, account_matches):
            return False
        if _entity_identity(account if isinstance(account, dict) else None) == _entity_identity(
            counter
        ):
            return False
    elif not _category_satisfied(row):
        return False

    if any(_FX_ISSUE_RE.search(text) for text in issue_texts):
        return False

    # A commit-time ledger rejection always needs review, regardless of the
    # error text (which may mention categories, currencies, and so on).
    if any(
        (isinstance(issue, dict) and issue.get("code") == "ledger_rejected")
        or _LEDGER_REJECTED_RE.search(_issue_text(issue))
        for issue in row.issues
    ):
        return False

    other_issues = [
        text
        for text in issue_texts
        if text
        and not _FX_ISSUE_RE.search(text)
        and not _CATEGORY_ISSUE_RE.search(text)
        and not _LEDGER_REJECTED_RE.search(text)
    ]
    duplicate_status = _duplicate_status(row)
    has_duplicate_signal = duplicate_status != "none" or any(
        _DUPLICATE_ISSUE_RE.search(text) for text in other_issues
    )
    if other_issues or has_duplicate_signal:
        if other_issues or duplicate_status != "none":
            return False

    return True


def row_needs_status_review(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> bool:
    """To review predicate: Status incomplete and not excluded."""
    if row.decision == "exclude":
        return False
    return not row_readiness_complete(row, account_matches=account_matches)


def count_rows_to_review(
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> int:
    return sum(
        1 for row in rows if row_needs_status_review(row, account_matches=account_matches)
    )
