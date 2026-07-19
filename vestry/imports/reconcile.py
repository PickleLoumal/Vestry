"""Unified row-issue reconciliation for CSV imports.

``row.issues`` used to be a one-shot snapshot written by the analysis
pipeline, and every edit endpoint had to remember to clear the issues it had
just fixed (five ad-hoc clearers grew that way, and ``assign_rows`` /
``confirm_accounts`` simply forgot ``unresolved_account`` — Bug 3/5).

``reconcile_row_issues`` replaces that pattern: it is a pure, idempotent
function from ``normalized_data`` (+ session account matches) to the derivable
subset of issues. Call it after **any** row mutation:

- **Derivable issues** are re-evaluated both ways: cleared when their
  condition is satisfied, and re-added when it is not (for example clearing a
  row's account brings ``unresolved_account`` back).
- **Account gate** is a single ladder per field (missing →
  ``unresolved_account``; proposal not approved → ``unapproved_*``; transfer
  source == destination → ``same_transfer_account``). Never emit both
  unresolved and unapproved for the same field.
- **Factual issues** record external facts the row data cannot re-derive
  (duplicate detection, semantic AI output, a commit-time ledger rejection).
  They are preserved verbatim; their lifecycle belongs to explicit user
  actions or pipeline stages.

New edit endpoints never need to know issue codes — they mutate
``normalized_data`` and reconcile.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from vestry.imports.contracts import CsvImportRow
from vestry.imports.fx_preflight import (
    SETTLEMENT_CONFIRMATION_REQUIRED,
    _account_native_currency,
    cross_currency_transfer_issue,
    settled_currency_mismatch_issue,
    suggest_transfer_settlement_from_source,
)
from vestry.imports.ledger_precheck import (
    LEDGER_REJECTED_CODE,
    ledger_precheck_issues,
)
from vestry.imports.matching import ExistingAccount

_VALID_TRANSACTION_TYPES = frozenset({"expense", "income", "transfer"})

_DIRECTION_ISSUE_CODES = frozenset(
    {
        "neutral_transaction",
        "unknown_transaction_direction",
        "excluded_source_direction",
    }
)

# Recomputed from scratch on every reconcile (bidirectional by construction).
# Account-gate codes share one ladder (see ``_account_gate_issues``): never
# keep both ``unresolved_account`` and ``unapproved_account`` for the same field.
_RECOMPUTED_ISSUE_CODES = frozenset(
    {
        "unsupported_currency",
        "amount_precision",
        "cross_currency_transfer_missing_settlement",
        "settled_currency_mismatch",
        "missing_category",
        "category_type_mismatch",
        "unresolved_account",
        "unapproved_account",
        "unapproved_counter_account",
        "same_transfer_account",
    }
)

# Facts the row data cannot re-derive; preserved verbatim.
FACTUAL_ISSUE_CODES = frozenset(
    {
        "possible_duplicate",
        "semantic_confirmation_required",
        "semantic_analysis_unresolved",
        "incomplete_schema_plan",
    }
)

# A commit-time ledger rejection is evidence about the *previous* row data.
# Reconcile only runs after a mutation, so the snapshot is stale by
# definition: clear it and let the next approve re-validate at the ledger.
_CLEARED_ON_EDIT_ISSUE_CODES = frozenset({LEDGER_REJECTED_CODE})

_UNRESOLVED_ACCOUNT_ISSUE = {
    "code": "unresolved_account",
    "message": "Choose an account for these transactions.",
    "field": "account",
}
_UNRESOLVED_COUNTER_ACCOUNT_ISSUE = {
    "code": "unresolved_account",
    "message": "Choose a destination account for this transfer.",
    "field": "counter_account",
}
_UNAPPROVED_ACCOUNT_ISSUE = {
    "code": "unapproved_account",
    "message": "Choose or approve an account before importing this row.",
    "field": "account",
}
_UNAPPROVED_COUNTER_ACCOUNT_ISSUE = {
    "code": "unapproved_counter_account",
    "message": (
        "Choose or approve a destination account before importing this transfer."
    ),
    "field": "counter_account",
}
_SAME_TRANSFER_ACCOUNT_ISSUE = {
    "code": "same_transfer_account",
    "message": "Choose two different accounts before importing this transfer.",
    "field": "counter_account",
}
_MISSING_CATEGORY_ISSUE = {
    "code": "missing_category",
    "message": "Choose a category for this row.",
    "field": "category",
}


def _category_type_mismatch_issue(data: dict[str, Any]) -> dict[str, Any] | None:
    transaction_type = str(data.get("transaction_type") or "").strip()
    category = data.get("category")
    if transaction_type not in {"expense", "income"} or not isinstance(category, dict):
        return None
    category_type = str(
        category.get("type") or category.get("category_type") or ""
    ).strip()
    if category_type not in {"expense", "income"} or category_type == transaction_type:
        return None
    return {
        "code": "category_type_mismatch",
        "message": (
            f"Choose an {transaction_type} category; the selected category is "
            f"{category_type}."
        ),
        "field": "category",
    }


def _entity_resolved(value: Any) -> bool:
    """The entity is a ledger row or an analysis proposal (materializable)."""

    return isinstance(value, dict) and bool(
        value.get("id") or value.get("proposal_key")
    )


def _entity_identity(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    identity = value.get("id") or value.get("proposal_key")
    if identity:
        return str(identity)
    name = str(value.get("name") or "").strip().casefold()
    return f"name:{name}" if name else None


def _approved_proposal_keys(account_matches: Iterable[dict[str, Any]]) -> set[str]:
    return {
        str(match["proposal_key"])
        for match in account_matches
        if match.get("resolution") == "create" and match.get("proposal_key")
    }


def _materializable(value: Any, approved_proposals: set[str]) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("id"):
        return True
    proposal_key = str(value.get("proposal_key") or "")
    return bool(proposal_key and proposal_key in approved_proposals)


def _valid_currency(value: Any) -> bool:
    return isinstance(value, str) and len(value.strip()) == 3


def _category_present(value: Any) -> bool:
    """Match Status checklist: a category shape with a display name."""

    return isinstance(value, dict) and bool(str(value.get("name") or "").strip())


def _account_gate_issues(
    data: dict[str, Any],
    *,
    account_matches: tuple[dict[str, Any], ...],
) -> list[dict[str, Any]]:
    """Single account-readiness ladder per field.

    Precedence (mutually exclusive on each field):
    1. No id/proposal → ``unresolved_account``
    2. Proposal present but not approved → ``unapproved_*``
    3. Transfer source == destination → ``same_transfer_account``
    """

    approved = _approved_proposal_keys(account_matches)
    account = data.get("account")
    issues: list[dict[str, Any]] = []
    if not _entity_resolved(account):
        issues.append(dict(_UNRESOLVED_ACCOUNT_ISSUE))
    elif not _materializable(account, approved):
        issues.append(dict(_UNAPPROVED_ACCOUNT_ISSUE))

    if data.get("transaction_type") != "transfer":
        return issues

    counter = data.get("counter_account")
    if not _entity_resolved(counter):
        issues.append(dict(_UNRESOLVED_COUNTER_ACCOUNT_ISSUE))
    elif not _materializable(counter, approved):
        issues.append(dict(_UNAPPROVED_COUNTER_ACCOUNT_ISSUE))
    elif (
        _materializable(account, approved)
        and _entity_identity(account) is not None
        and _entity_identity(account) == _entity_identity(counter)
    ):
        issues.append(dict(_SAME_TRANSFER_ACCOUNT_ISSUE))
    return issues


def _derivable_issue_satisfied(
    issue: dict[str, Any],
    *,
    data: dict[str, Any],
    account_matches: tuple[dict[str, Any], ...],
    accounts: tuple[ExistingAccount, ...],
) -> bool | None:
    """True → drop the issue; False → keep it; None → not a derivable issue."""

    code = str(issue.get("code") or "")
    transaction_type = data.get("transaction_type")
    account = data.get("account")
    counter_account = data.get("counter_account")

    if code in _DIRECTION_ISSUE_CODES:
        return transaction_type in _VALID_TRANSACTION_TYPES

    if code == "unresolved_account":
        if issue.get("field") == "counter_account":
            return transaction_type != "transfer" or _entity_resolved(counter_account)
        return _entity_resolved(account)

    if code == "unresolved_account_currency":
        return _entity_resolved(account)

    if code == "unapproved_account":
        # Missing account is ``unresolved_account``'s job — never both.
        if not _entity_resolved(account):
            return True
        return _materializable(account, _approved_proposal_keys(account_matches))

    if code == "unapproved_counter_account":
        if transaction_type != "transfer":
            return True
        if not _entity_resolved(counter_account):
            return True
        return _materializable(
            counter_account, _approved_proposal_keys(account_matches)
        )

    if code == "same_transfer_account":
        if transaction_type != "transfer":
            return True
        source = _entity_identity(account)
        destination = _entity_identity(counter_account)
        return source is None or destination is None or source != destination

    if code == "withdrawal_account_unresolved":
        if transaction_type in {"expense", "income"}:
            return True
        if transaction_type != "transfer":
            return False
        source = _entity_identity(account)
        destination = _entity_identity(counter_account)
        return (
            source is not None
            and destination is not None
            and source != destination
        )

    if code == "currency_confirmation_required":
        return bool(data.get("currency_confirmed"))

    if code == "settlement_confirmation_required":
        return (
            transaction_type != "transfer" or data.get("settlement_confirmed") is True
        )

    if code == "invalid_date":
        return bool(data.get("date"))

    if code == "invalid_amount":
        amount = data.get("amount")
        return amount is not None and amount != 0

    if code == "invalid_currency":
        return _valid_currency(data.get("currency"))

    if code == "invalid_settled_amount":
        settled_amount = data.get("settled_amount")
        return settled_amount is not None and float(settled_amount) > 0

    if code == "invalid_settled_currency":
        return _valid_currency(data.get("settled_currency"))

    if code == "settled_currency_mismatch":
        settled_currency = str(data.get("settled_currency") or "").upper()
        if data.get("settled_amount") is None or not settled_currency:
            return False
        native = _account_native_currency(
            data.get("counter_account")
            if transaction_type == "transfer"
            else data.get("account"),
            accounts=accounts,
            account_matches=account_matches,
        )
        return native is None or settled_currency == native

    if code == "missing_historical_fx_rate":
        if (
            data.get("settled_amount") is not None
            or data.get("executed_fx_rate") is not None
        ):
            return True
        native = _account_native_currency(
            data.get("counter_account")
            if transaction_type == "transfer"
            else data.get("account"),
            accounts=accounts,
            account_matches=account_matches,
        )
        source_currency = str(data.get("currency") or "").upper()
        return bool(native and source_currency == native)

    if code == "missing_category":
        return data.get("transaction_type") == "transfer" or _category_present(
            data.get("category")
        )

    return None


def reconcile_row_issues(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
    accounts: tuple[ExistingAccount, ...] = (),
    edited: bool = True,
) -> CsvImportRow:
    """Re-derive the derivable issues from ``normalized_data``.

    Pure and idempotent; safe to call after every row or session mutation.
    Factual issues and unknown codes pass through untouched, preserving order.

    ``edited=False`` is the read-time (presentation) mode: a commit-rejection
    snapshot (``ledger_rejected``) is only stale after a mutation, so reads
    must keep it — it is what returns a failed row to "to review".
    """

    if row.transaction_id is not None:
        return row

    data = dict(row.normalized_data)
    matches = tuple(account_matches)
    suggestion = suggest_transfer_settlement_from_source(
        data,
        accounts=accounts,
        account_matches=matches,
    )
    if suggestion is not None:
        data.update(suggestion)

    withdrawal_issue_resolved = False
    kept: list[dict[str, Any] | Any] = []
    for issue in row.issues:
        if not isinstance(issue, dict):
            kept.append(issue)
            continue
        code = str(issue.get("code") or "")
        if code in _RECOMPUTED_ISSUE_CODES:
            continue  # re-added fresh below when still applicable
        if edited and code in _CLEARED_ON_EDIT_ISSUE_CODES:
            continue  # stale after this edit; the next commit re-checks
        satisfied = _derivable_issue_satisfied(
            issue,
            data=data,
            account_matches=matches,
            accounts=accounts,
        )
        if satisfied is True:
            if code == "withdrawal_account_unresolved":
                withdrawal_issue_resolved = True
            continue
        kept.append(issue)

    fresh: list[dict[str, Any]] = []
    has_draft = bool(data.get("date")) and data.get("amount") is not None
    if has_draft and row.decision != "exclude":
        fresh.extend(_account_gate_issues(data, account_matches=matches))
        if data.get("transaction_type") != "transfer" and not _category_present(
            data.get("category")
        ):
            fresh.append(dict(_MISSING_CATEGORY_ISSUE))
        category_type_mismatch = _category_type_mismatch_issue(data)
        if category_type_mismatch is not None:
            fresh.append(category_type_mismatch)
        if (
            data.get("transaction_type") == "transfer"
            and data.get("settled_amount") is not None
            and data.get("settlement_confirmed") is False
        ):
            fresh.append(dict(SETTLEMENT_CONFIRMATION_REQUIRED))
        cross_currency = cross_currency_transfer_issue(
            data,
            accounts=accounts,
            account_matches=matches,
        )
        if cross_currency is not None:
            fresh.append(cross_currency)
        settlement_mismatch = settled_currency_mismatch_issue(
            data,
            accounts=accounts,
            account_matches=matches,
        )
        if settlement_mismatch is not None:
            fresh.append(settlement_mismatch)
        fresh.extend(dict(issue) for issue in ledger_precheck_issues(data))

    seen = {
        (str(issue.get("code") or ""), str(issue.get("field") or ""))
        for issue in kept
        if isinstance(issue, dict)
    }
    for issue in fresh:
        key = (str(issue.get("code") or ""), str(issue.get("field") or ""))
        if key in seen:
            continue
        seen.add(key)
        kept.append(issue)

    next_issues = tuple(kept)
    next_relationship = row.relationship
    if withdrawal_issue_resolved:
        if data.get("transaction_type") != "transfer":
            next_relationship = None
        elif isinstance(next_relationship, dict):
            account = data.get("account")
            counter_account = data.get("counter_account")
            next_relationship = {
                **next_relationship,
                "status": "auto_resolved",
                "reason": "Source and destination accounts were confirmed.",
                "source_account": (
                    str(account.get("name") or "")
                    if isinstance(account, dict)
                    else None
                ),
                "destination_account": (
                    str(counter_account.get("name") or "")
                    if isinstance(counter_account, dict)
                    else None
                ),
            }
    data_changed = data != dict(row.normalized_data)
    relationship_changed = next_relationship != row.relationship
    if next_issues == row.issues and not data_changed and not relationship_changed:
        return row
    return replace(
        row,
        normalized_data=data,
        issues=next_issues,
        relationship=next_relationship,
    )


def reconcile_rows(
    rows: Iterable[CsvImportRow],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
    accounts: tuple[ExistingAccount, ...] = (),
) -> list[CsvImportRow]:
    return [
        reconcile_row_issues(row, account_matches=account_matches, accounts=accounts)
        for row in rows
    ]


__all__ = [
    "FACTUAL_ISSUE_CODES",
    "reconcile_row_issues",
    "reconcile_rows",
]
