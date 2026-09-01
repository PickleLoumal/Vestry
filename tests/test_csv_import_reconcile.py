"""Unified row-issue reconciliation (derivable vs. factual issues)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)  # CsvImportStatus used by assign → ready assertions
from vestry.imports.matching import ExistingAccount
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.store import CsvImportStateError, InMemoryCsvImportStore

UNRESOLVED_ACCOUNT = {
    "code": "unresolved_account",
    "message": "Choose an account for these transactions.",
    "field": "account",
}
POSSIBLE_DUPLICATE = {
    "code": "possible_duplicate",
    "message": "This row looks like an existing transaction.",
    "field": "duplicate",
}
NEUTRAL_TRANSACTION = {
    "code": "neutral_transaction",
    "message": "Decide whether this neutral row is income, expense or transfer.",
    "field": "direction",
}


def _row(**overrides: object) -> CsvImportRow:
    base = {
        "id": uuid4(),
        "row_number": 1,
        "raw_data": {},
        "normalized_data": {
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            # Default category keeps non-category tests focused; missing_category
            # has its own coverage below.
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        "confidence": 1.0,
        "decision": "include",
        "issues": (),
        "duplicate": None,
        "relationship": None,
        "fingerprint": None,
        "transaction_id": None,
    }
    base.update(overrides)
    return CsvImportRow(**base)  # type: ignore[arg-type]


def test_expense_without_category_emits_missing_category() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {"id": str(uuid4()), "name": "微信零钱"},
        }
    )
    issues = reconcile_row_issues(row).issues
    assert [(issue["code"], issue["field"]) for issue in issues] == [
        ("missing_category", "category")
    ]
    assert issues[0]["message"] == "Choose a category for this row."


def test_assigning_category_clears_missing_category() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "income",
            "account": {"id": str(uuid4()), "name": "微信零钱"},
        },
        issues=(
            {
                "code": "missing_category",
                "message": "Choose a category for this row.",
                "field": "category",
            },
        ),
    )
    resolved = replace(
        row,
        normalized_data={
            **row.normalized_data,
            "category": {"id": str(uuid4()), "name": "Refunds"},
        },
    )
    assert reconcile_row_issues(resolved).issues == ()


def test_parent_category_issue_from_legacy_import_is_cleared_on_read() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {"id": str(uuid4()), "name": "Cash"},
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        issues=(
            {
                "code": "source_parent_category_requires_leaf",
                "message": "Choose a child category.",
                "field": "category",
            },
        )
    )

    assert reconcile_row_issues(row, edited=False).issues == ()


def test_income_with_expense_category_emits_type_mismatch() -> None:
    row = _row(
        normalized_data={
            "date": "2026-03-03",
            "amount": 60.0,
            "currency": "CNY",
            "transaction_type": "income",
            "account": {"id": str(uuid4()), "name": "工商银行"},
            "category": {
                "id": str(uuid4()),
                "name": "转账",
                "type": "expense",
            },
        }
    )

    issues = reconcile_row_issues(row).issues

    assert [(issue["code"], issue["field"]) for issue in issues] == [
        ("category_type_mismatch", "category")
    ]
    assert "income category" in issues[0]["message"]


def test_transfer_does_not_require_category() -> None:
    source = str(uuid4())
    dest = str(uuid4())
    accounts = (
        ExistingAccount(source, "A", "CNY"),
        ExistingAccount(dest, "B", "CNY"),
    )
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 100.0,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source, "name": "A"},
            "counter_account": {"id": dest, "name": "B"},
        }
    )
    codes = {
        issue["code"]
        for issue in reconcile_row_issues(row, accounts=accounts).issues
        if isinstance(issue, dict)
    }
    assert "missing_category" not in codes
    # Same-currency source suggestion still needs an explicit confirm.
    assert "settlement_confirmation_required" in codes


def test_resolving_account_clears_unresolved_account() -> None:
    row = _row(issues=(UNRESOLVED_ACCOUNT,))
    row = replace(
        row,
        normalized_data={
            **row.normalized_data,
            "account": {"id": str(uuid4()), "name": "微信零钱"},
        },
    )
    reconciled = reconcile_row_issues(row)
    assert reconciled.issues == ()


def test_clearing_account_brings_unresolved_account_back() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {"id": str(uuid4()), "name": "招商银行"},
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
    )
    assert reconcile_row_issues(row).issues == ()
    data = dict(row.normalized_data)
    data.pop("account")
    cleared = replace(row, normalized_data=data)
    codes = [issue["code"] for issue in reconcile_row_issues(cleared).issues]
    assert codes == ["unresolved_account"]


def test_transfer_requires_counter_account_bidirectionally() -> None:
    source = str(uuid4())
    dest = str(uuid4())
    accounts = (
        ExistingAccount(source, "零钱", "CNY"),
        ExistingAccount(dest, "储蓄卡", "CNY"),
    )
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 100.0,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source, "name": "零钱"},
        },
    )
    issues = reconcile_row_issues(row, accounts=accounts).issues
    assert ("unresolved_account", "counter_account") in [
        (issue["code"], issue["field"]) for issue in issues if isinstance(issue, dict)
    ]
    # Destination unset → source amount is offered as a confirmable suggestion.
    assert ("settlement_confirmation_required", "settled_amount") in [
        (issue["code"], issue["field"]) for issue in issues if isinstance(issue, dict)
    ]
    resolved = replace(
        row,
        normalized_data={
            **row.normalized_data,
            "counter_account": {"id": dest, "name": "储蓄卡"},
        },
        issues=issues,
    )
    resolved_codes = {
        issue["code"]
        for issue in reconcile_row_issues(resolved, accounts=accounts).issues
        if isinstance(issue, dict)
    }
    assert "unresolved_account" not in resolved_codes
    assert "settlement_confirmation_required" in resolved_codes


def test_factual_issues_are_preserved() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        issues=(POSSIBLE_DUPLICATE, UNRESOLVED_ACCOUNT),
    )
    reconciled = reconcile_row_issues(row)
    assert reconciled.issues == (POSSIBLE_DUPLICATE,)


def test_direction_issue_clears_once_type_is_valid() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        issues=(NEUTRAL_TRANSACTION,),
    )
    still_neutral = reconcile_row_issues(row)
    assert [issue["code"] for issue in still_neutral.issues] == ["neutral_transaction"]
    typed = replace(
        still_neutral,
        normalized_data={**row.normalized_data, "transaction_type": "transfer"},
    )
    codes = [issue["code"] for issue in reconcile_row_issues(typed).issues]
    assert "neutral_transaction" not in codes
    assert "missing_category" not in codes


def test_reconcile_is_idempotent() -> None:
    row = _row(issues=(UNRESOLVED_ACCOUNT, POSSIBLE_DUPLICATE))
    once = reconcile_row_issues(row)
    twice = reconcile_row_issues(once)
    assert once.issues == twice.issues


def test_committed_rows_are_left_untouched() -> None:
    row = _row(transaction_id=uuid4(), issues=(UNRESOLVED_ACCOUNT,))
    assert reconcile_row_issues(row) is row


def test_unapproved_account_clears_when_proposal_is_approved() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {"proposal_key": "acct-1", "name": "New account"},
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        issues=(
            {
                "code": "unapproved_account",
                "message": "Approve the proposed account first.",
                "field": "account",
            },
        ),
    )
    unapproved = reconcile_row_issues(row, account_matches=())
    assert [issue["code"] for issue in unapproved.issues] == ["unapproved_account"]
    approved = reconcile_row_issues(
        row,
        account_matches=(
            {"proposal_key": "acct-1", "resolution": "create", "currency": "CNY"},
        ),
    )
    assert approved.issues == ()


def test_missing_account_emits_only_unresolved_not_unapproved() -> None:
    """Account gate is a ladder: empty → unresolved; never both with unapproved."""

    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 94.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "category": {"id": str(uuid4()), "name": "生活服务"},
        },
        issues=(
            {
                "code": "unresolved_account",
                "message": "Choose an account for these transactions.",
                "field": "account",
            },
            {
                "code": "unapproved_account",
                "message": ("Choose or approve an account before importing this row."),
                "field": "account",
            },
        ),
    )
    codes = [issue["code"] for issue in reconcile_row_issues(row).issues]
    assert codes == ["unresolved_account"]


def test_read_time_reconcile_keeps_ledger_rejected() -> None:
    """A commit-rejection snapshot is only stale after an edit, never a read.

    Regression: read-time hydration must not swallow ``ledger_rejected`` —
    it is the issue that returns a failed row to "to review" after a partial
    import (banner count says N, list must show the same N rows).
    """

    ledger_rejected = {
        "code": "ledger_rejected",
        "message": "Ledger rejected this row: account currency mismatch.",
        "field": "row",
    }
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {"id": str(uuid4()), "name": "工商银行储蓄卡"},
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        issues=(ledger_rejected,),
    )
    read = reconcile_row_issues(row, edited=False)
    assert [issue["code"] for issue in read.issues] == ["ledger_rejected"]
    edited = reconcile_row_issues(row)
    assert edited.issues == ()


def test_unapproved_account_not_emitted_when_account_missing() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        issues=(
            {
                "code": "unapproved_account",
                "message": ("Choose or approve an account before importing this row."),
                "field": "account",
            },
        ),
    )
    codes = [issue["code"] for issue in reconcile_row_issues(row).issues]
    assert codes == ["unresolved_account"]


def _session(*, session_id: UUID, owner_user_id: str) -> CsvImportSession:
    now = datetime.now(timezone.utc)
    return CsvImportSession(
        id=session_id,
        owner_user_id=owner_user_id,
        ledger_id=UUID(int=2),
        status=CsvImportStatus.NEEDS_INPUT,
        filename="rows.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="a" * 64,
        schema_fingerprint=None,
        encoding=None,
        delimiter=None,
        header_row=None,
        version=1,
        progress=CsvImportProgress(stage="needs_input", completed=1, total=1),
        task_id=None,
        counts={
            "total": 1,
            "included": 0,
            "excluded": 0,
            "duplicates": 0,
            "issues": 1,
            "to_review": 1,
        },
        mapping={},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )


async def test_assign_rows_clears_unresolved_account_issue() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=11)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    row = _row(
        decision="include",
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "category": {"id": str(uuid4()), "name": "Food"},
        },
        issues=(UNRESOLVED_ACCOUNT,),
    )
    store._rows[session_id] = [row]

    updated = await store.assign_rows(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_ids={row.id},
        field="account",
        entity={"id": str(uuid4()), "name": "招商银行"},
    )

    assert store._rows[session_id][0].issues == ()
    assert updated.counts["to_review"] == 0
    assert updated.status is CsvImportStatus.READY
    assert "approve" in updated.allowed_actions


async def test_assign_counter_account_clears_destination_issue() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=12)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    row = _row(
        decision="include",
        normalized_data={
            "date": "2026-07-01",
            "amount": 100.0,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": str(uuid4()), "name": "零钱"},
        },
        issues=(
            {
                "code": "unresolved_account",
                "message": "Choose a destination account for this transfer.",
                "field": "counter_account",
            },
        ),
    )
    store._rows[session_id] = [row]

    updated = await store.assign_rows(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_ids={row.id},
        field="counter_account",
        entity={"id": str(uuid4()), "name": "现金"},
    )

    reconciled = store._rows[session_id][0]
    assert reconciled.normalized_data["counter_account"]["name"] == "现金"
    assert not any(
        isinstance(issue, dict) and issue.get("field") == "counter_account"
        for issue in reconciled.issues
    )
    # Without the accounts catalog, identified destinations do not invent a
    # same-currency settlement suggestion — leave Add Received amount empty.
    assert not any(
        isinstance(issue, dict)
        and issue.get("code") == "settlement_confirmation_required"
        for issue in reconciled.issues
    )
    assert updated.counts["to_review"] == 0
    assert updated.status is CsvImportStatus.READY


async def test_assign_counter_account_clears_resolved_withdrawal_issue() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=120)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    row = _row(
        decision="include",
        normalized_data={
            "date": "2026-02-14",
            "amount": 6999.92,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": str(uuid4()), "name": "余额"},
        },
        issues=(
            {
                "code": "withdrawal_account_unresolved",
                "message": (
                    "Withdrawal needs distinct source and destination accounts."
                ),
                "field": "relationship",
            },
        ),
        relationship={
            "layer": 1,
            "status": "needs_confirmation",
            "classification": "transfer",
            "confidence": 1.0,
            "reason": "Withdrawal needs distinct source and destination accounts.",
            "related_row_numbers": [910],
            "source_account": None,
            "destination_account": None,
        },
    )
    store._rows[session_id] = [row]

    updated = await store.assign_rows(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_ids={row.id},
        field="counter_account",
        entity={"id": str(uuid4()), "name": "中国工商银行储蓄卡(3423)"},
    )

    reconciled = store._rows[session_id][0]
    assert reconciled.issues == ()
    assert reconciled.relationship == {
        **row.relationship,
        "status": "auto_resolved",
        "reason": "Source and destination accounts were confirmed.",
        "source_account": "余额",
        "destination_account": "中国工商银行储蓄卡(3423)",
    }
    assert updated.counts["to_review"] == 0
    assert updated.status is CsvImportStatus.READY


def test_unresolved_withdrawal_issue_survives_until_type_is_decided() -> None:
    issue = {
        "code": "withdrawal_account_unresolved",
        "message": "Withdrawal needs distinct source and destination accounts.",
        "field": "relationship",
    }
    relationship = {
        "layer": 1,
        "status": "needs_confirmation",
        "classification": "transfer",
        "confidence": 1.0,
        "reason": "Withdrawal needs distinct source and destination accounts.",
        "related_row_numbers": [910],
        "source_account": None,
        "destination_account": None,
    }
    row = _row(
        normalized_data={
            "date": "2026-02-14",
            "amount": 6999.92,
            "currency": "CNY",
            "transaction_type": "unknown",
            "account": {"id": str(uuid4()), "name": "余额"},
        },
        issues=(issue,),
        relationship=relationship,
    )

    assert issue in reconcile_row_issues(row).issues

    resolved_as_income = reconcile_row_issues(
        replace(
            row,
            normalized_data={
                **row.normalized_data,
                "transaction_type": "income",
                "category": {"id": str(uuid4()), "name": "Other income"},
            },
        )
    )
    assert issue not in resolved_as_income.issues
    assert resolved_as_income.relationship is None


async def test_assign_counter_account_rejects_non_transfer_rows() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=14)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    row = _row()  # expense row
    store._rows[session_id] = [row]

    with pytest.raises(CsvImportStateError):
        await store.assign_rows(
            session_id=session_id,
            owner_user_id=owner,
            version=1,
            row_ids={row.id},
            field="counter_account",
            entity={"id": str(uuid4()), "name": "现金"},
        )


async def test_update_row_transaction_type_reconciles_and_keeps_amount_absolute() -> (
    None
):
    store = InMemoryCsvImportStore()
    session_id = UUID(int=13)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "category": {"id": str(uuid4()), "name": "Food", "type": "expense"},
        },
        issues=(NEUTRAL_TRANSACTION,),
    )
    store._rows[session_id] = [row]

    await store.update_row_transaction_type(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_id=row.id,
        transaction_type="transfer",
    )

    stored = store._rows[session_id][0]
    assert stored.normalized_data["transaction_type"] == "transfer"
    assert stored.normalized_data["amount"] == "25.0"  # Decimal string, no sign flip
    assert "category" not in stored.normalized_data  # transfers carry none
    codes = [issue["code"] for issue in stored.issues]
    assert "neutral_transaction" not in codes
    # The existing transfer blockers take over via reconcile.
    assert ("unresolved_account", "counter_account") in [
        (issue["code"], issue["field"]) for issue in stored.issues
    ]


async def test_transaction_type_round_trip_clears_transfer_only_state() -> None:
    """Income → transfer → income is reversible at the domain boundary."""

    store = InMemoryCsvImportStore()
    session_id = UUID(int=15)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    category = {"id": str(uuid4()), "name": "Transfer income", "type": "income"}
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 249.0,
            "currency": "CNY",
            "transaction_type": "income",
            "account": {"id": str(uuid4()), "name": "Savings"},
            "category": category,
        }
    )
    store._rows[session_id] = [row]

    transfer_session = await store.update_row_transaction_type(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_id=row.id,
        transaction_type="transfer",
    )
    transfer_row = store._rows[session_id][0]
    assert transfer_row.normalized_data["settlement_confirmed"] is False
    assert any(
        issue.get("code") == "settlement_confirmation_required"
        for issue in transfer_row.issues
    )

    restored = await store.update_row_transaction_type(
        session_id=session_id,
        owner_user_id=owner,
        version=transfer_session.version,
        row_id=row.id,
        transaction_type="income",
    )

    restored_row = store._rows[session_id][0]
    assert restored_row.normalized_data["category"] == category
    assert "counter_account" not in restored_row.normalized_data
    assert "settled_amount" not in restored_row.normalized_data
    assert "settled_currency" not in restored_row.normalized_data
    assert "settlement_confirmed" not in restored_row.normalized_data
    assert not any(
        issue.get("code") == "settlement_confirmation_required"
        for issue in restored_row.issues
    )
    assert restored.counts["to_review"] == 0
    assert restored.status is CsvImportStatus.READY


async def test_duplicate_decision_skips_rows_without_a_duplicate_signal() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=14)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n2\n",
    )
    flagged = _row(
        duplicate={
            "status": "possible",
            "matches": [
                {"transaction_id": "csv-row:2", "kind": "in_file", "confidence": 0.9}
            ],
        },
    )
    clean = _row(row_number=2)
    store._rows[session_id] = [flagged, clean]

    await store.apply_duplicate_decisions(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_ids={flagged.id, clean.id},  # bulk selections may include clean rows
        decision="confirmed_duplicate",
    )

    stored_flagged, stored_clean = store._rows[session_id]
    assert stored_flagged.duplicate["decision"] == "confirmed_duplicate"
    assert stored_flagged.duplicate["matches"]  # detection stays traceable
    assert stored_flagged.decision == "exclude"
    assert stored_clean.duplicate is None
    assert stored_clean.decision == "include"


async def test_confirm_accounts_clears_unresolved_account_issue() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=12)
    owner = "reconcile-owner"
    session = _session(session_id=session_id, owner_user_id=owner)
    session = replace(
        session,
        account_matches=(
            {
                "source_value": "招商银行",
                "entity_id": None,
                "entity_name": "招商银行",
                "resolution": "create",
                "confidence": 1.0,
                "proposal_key": "acct-1",
            },
        ),
    )
    await store.create_session(session, raw_bytes=b"data\n1\n")
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 25.0,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {
                "proposal_key": "acct-1",
                "name": "招商银行",
                "source_value": "招商银行",
            },
            "category": {"id": str(uuid4()), "name": "Dining"},
        },
        issues=(UNRESOLVED_ACCOUNT, POSSIBLE_DUPLICATE),
    )
    store._rows[session_id] = [row]

    updated = await store.confirm_accounts(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        assignments=[
            {
                "source_value": "招商银行",
                "name": "招商银行",
                "proposal_key": "acct-1",
                "currency": "CNY",
            }
        ],
    )

    stored = store._rows[session_id][0]
    assert stored.normalized_data["account"]["id"]
    assert stored.issues == (POSSIBLE_DUPLICATE,)
    assert updated.counts["to_review"] == 1  # duplicate check still pending


async def test_confirm_accounts_merge_key_maps_multiple_sources_to_one_account(
) -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=15)
    owner = "merge-reconcile-owner"
    session = replace(
        _session(session_id=session_id, owner_user_id=owner),
        account_matches=(
            {
                "source_value": "花呗",
                "entity_name": "花呗",
                "resolution": "create",
                "proposal_key": "acct-huabei",
            },
            {
                "source_value": "花呗&碰一下立减",
                "entity_name": "花呗&碰一下立减",
                "resolution": "create",
                "proposal_key": "acct-huabei-discount",
            },
        ),
    )
    await store.create_session(session, raw_bytes=b"data\n1\n2\n")
    store._rows[session_id] = [
        _row(
            row_number=1,
            normalized_data={
                "account": {
                    "proposal_key": "acct-huabei",
                    "source_value": "花呗",
                }
            },
        ),
        _row(
            row_number=2,
            normalized_data={
                "account": {
                    "proposal_key": "acct-huabei-discount",
                    "source_value": "花呗&碰一下立减",
                }
            },
        ),
    ]

    updated = await store.confirm_accounts(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        assignments=[
            {
                "source_value": "花呗",
                "proposal_key": "acct-huabei",
                "merge_key": "csv-account-merge-0",
                "name": "花呗",
                "currency": "CNY",
            },
            {
                "source_value": "花呗&碰一下立减",
                "proposal_key": "acct-huabei-discount",
                "merge_key": "csv-account-merge-0",
                "name": "花呗",
                "currency": "CNY",
            },
        ],
    )

    first_account = store._rows[session_id][0].normalized_data["account"]
    second_account = store._rows[session_id][1].normalized_data["account"]
    assert first_account["id"] == second_account["id"]
    assert first_account["name"] == second_account["name"] == "花呗"
    assert {
        match["entity_id"] for match in updated.account_matches
    } == {first_account["id"]}


def test_same_currency_transfer_prefills_settlement_for_confirmation() -> None:
    source_id = str(uuid4())
    dest_id = str(uuid4())
    accounts = (
        ExistingAccount(source_id, "CNY wallet", "CNY"),
        ExistingAccount(dest_id, "CNY savings", "CNY"),
    )
    row = _row(
        normalized_data={
            "date": "2026-07-02",
            "amount": 294.79,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "CNY wallet"},
            "counter_account": {"id": dest_id, "name": "CNY savings"},
        }
    )

    reconciled = reconcile_row_issues(row, accounts=accounts)

    assert reconciled.normalized_data["settled_amount"] == "294.79"
    assert reconciled.normalized_data["settled_currency"] == "CNY"
    assert reconciled.normalized_data["settlement_confirmed"] is False
    assert any(
        issue.get("code") == "settlement_confirmation_required"
        for issue in reconciled.issues
        if isinstance(issue, dict)
    )


def test_cross_currency_transfer_does_not_invent_settlement_amount() -> None:
    source_id = str(uuid4())
    dest_id = str(uuid4())
    accounts = (
        ExistingAccount(source_id, "CNY wallet", "CNY"),
        ExistingAccount(dest_id, "USD wallet", "USD"),
    )
    row = _row(
        normalized_data={
            "date": "2026-07-02",
            "amount": 294.79,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "CNY wallet"},
            "counter_account": {"id": dest_id, "name": "USD wallet"},
        }
    )

    reconciled = reconcile_row_issues(row, accounts=accounts)

    assert reconciled.normalized_data.get("settled_amount") is None
    issues = [issue for issue in reconciled.issues if isinstance(issue, dict)]
    assert any(
        issue.get("code") == "cross_currency_transfer_missing_settlement"
        for issue in issues
    )
    assert any("from CNY to USD" in str(issue.get("message") or "") for issue in issues)


def test_cross_currency_transfer_uses_persisted_account_currency_snapshot() -> None:
    """Review-time validation must not depend on a later account DB lookup."""

    source_id = str(uuid4())
    dest_id = str(uuid4())
    row = _row(
        normalized_data={
            "date": "2026-07-02",
            "amount": 2_477.4,
            "currency": "HKD",
            "transaction_type": "transfer",
            "account": {
                "id": source_id,
                "name": "HSBC One",
                "currency": "HKD",
            },
            "counter_account": {
                "id": dest_id,
                "name": "Cash",
                "currency": "JPY",
            },
        }
    )

    reconciled = reconcile_row_issues(row)

    issues = [issue for issue in reconciled.issues if isinstance(issue, dict)]
    assert any(
        issue.get("code") == "cross_currency_transfer_missing_settlement"
        for issue in issues
    )
    assert any("from HKD to JPY" in str(issue.get("message") or "") for issue in issues)


def test_settlement_currency_mismatch_recomputes_after_destination_change() -> None:
    source_id = str(uuid4())
    dest_id = str(uuid4())
    row = _row(
        normalized_data={
            "date": "2026-07-02",
            "amount": 100.0,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {
                "id": source_id,
                "name": "CNY wallet",
                "currency": "CNY",
            },
            "counter_account": {
                "id": dest_id,
                "name": "USD wallet",
                "currency": "USD",
            },
            "settled_amount": 100.0,
            "settled_currency": "CNY",
            "settlement_confirmed": True,
        }
    )

    mismatched = reconcile_row_issues(row)
    mismatch_codes = {
        issue.get("code") for issue in mismatched.issues if isinstance(issue, dict)
    }
    assert "settled_currency_mismatch" in mismatch_codes

    same_currency = replace(
        mismatched,
        normalized_data={
            **mismatched.normalized_data,
            "counter_account": {
                "id": dest_id,
                "name": "CNY savings",
                "currency": "CNY",
            },
        },
    )
    reconciled = reconcile_row_issues(same_currency)
    assert not any(
        isinstance(issue, dict) and issue.get("code") == "settled_currency_mismatch"
        for issue in reconciled.issues
    )


def test_cross_currency_issue_uses_row_currency_not_source_account_native() -> None:
    """Stale source-account match currency must not invent HKD→CNY."""

    source_id = str(uuid4())
    dest_id = str(uuid4())
    accounts = (
        ExistingAccount(source_id, "微信零钱", "CNY"),
        ExistingAccount(dest_id, "招商银行", "CNY"),
    )
    # Match catalog wrongly tags the source as HKD (e.g. file default), while
    # the row is booked in CNY and both ledger accounts are CNY.
    account_matches = (
        {
            "entity_id": source_id,
            "source_value": "微信零钱",
            "currency": "HKD",
            "resolution": "existing",
        },
        {
            "entity_id": dest_id,
            "source_value": "招商银行",
            "currency": "CNY",
            "resolution": "existing",
        },
    )
    row = _row(
        normalized_data={
            "date": "2026-07-02",
            "amount": 100.0,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "微信零钱"},
            "counter_account": {"id": dest_id, "name": "招商银行"},
        }
    )

    reconciled = reconcile_row_issues(
        row, accounts=accounts, account_matches=account_matches
    )

    assert not any(
        isinstance(issue, dict)
        and issue.get("code") == "cross_currency_transfer_missing_settlement"
        for issue in reconciled.issues
    )
    # Same-currency suggestion from the CNY booking, not the stale HKD tag.
    assert reconciled.normalized_data.get("settled_currency") == "CNY"
    assert reconciled.normalized_data.get("settlement_confirmed") is False


def test_cross_currency_issue_ignores_stale_match_when_only_matches_available() -> None:
    """Reconcile-on-read often has matches but no accounts catalog."""

    source_id = str(uuid4())
    dest_id = str(uuid4())
    account_matches = (
        {
            "entity_id": source_id,
            "currency": "HKD",
            "resolution": "existing",
        },
        {
            "entity_id": dest_id,
            "currency": "CNY",
            "resolution": "existing",
        },
    )
    row = _row(
        normalized_data={
            "date": "2026-07-02",
            "amount": 100.0,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "微信零钱"},
            "counter_account": {"id": dest_id, "name": "招商银行"},
        }
    )

    # Without the accounts catalog, destination currency still comes from the
    # match — but "from" must stay the row booking currency (CNY), so CNY→CNY
    # when the dest match is CNY (no false HKD→CNY from the source match).
    reconciled = reconcile_row_issues(row, account_matches=account_matches)
    assert not any(
        isinstance(issue, dict)
        and issue.get("code") == "cross_currency_transfer_missing_settlement"
        for issue in reconciled.issues
    )


@pytest.mark.asyncio
async def test_confirming_settlement_clears_settlement_confirmation_required() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=21)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    source_id = str(uuid4())
    dest_id = str(uuid4())
    row = _row(
        id=uuid4(),
        normalized_data={
            "date": "2026-07-02",
            "amount": 294.79,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "CNY wallet"},
            "counter_account": {"id": dest_id, "name": "CNY savings"},
            "settled_amount": 294.79,
            "settled_currency": "CNY",
            "settlement_confirmed": False,
        },
        issues=(
            {
                "code": "settlement_confirmation_required",
                "message": (
                    "Confirm the received amount suggested from the source transfer."
                ),
                "field": "settled_amount",
            },
        ),
    )
    store._rows[session_id] = [row]

    await store.update_row_settlement(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_id=row.id,
        settled_amount=294.79,
        settled_currency="CNY",
    )

    stored = store._rows[session_id][0]
    assert stored.normalized_data["settlement_confirmed"] is True
    assert not any(
        isinstance(issue, dict)
        and issue.get("code") == "settlement_confirmation_required"
        for issue in stored.issues
    )


@pytest.mark.asyncio
async def test_per_match_duplicate_decision_keeps_row_pending_until_all_resolved() -> (
    None
):
    store = InMemoryCsvImportStore()
    session_id = UUID(int=22)
    owner = "reconcile-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner),
        raw_bytes=b"data\n1\n",
    )
    row = _row(
        id=uuid4(),
        duplicate={
            "status": "possible",
            "decision": "none",
            "matches": [
                {"transaction_id": "csv-row:54", "kind": "in_file", "confidence": 0.95},
                {"transaction_id": "csv-row:53", "kind": "in_file", "confidence": 0.9},
            ],
        },
        issues=(POSSIBLE_DUPLICATE,),
    )
    store._rows[session_id] = [row]

    await store.apply_duplicate_decisions(
        session_id=session_id,
        owner_user_id=owner,
        version=1,
        row_ids={row.id},
        decision="not_duplicate",
        match_transaction_id="csv-row:54",
    )
    partial = store._rows[session_id][0]
    assert partial.duplicate["matches"][0]["decision"] == "not_duplicate"
    assert partial.duplicate["matches"][1].get("decision") in {None, "none"}
    assert partial.duplicate["decision"] == "none"

    await store.apply_duplicate_decisions(
        session_id=session_id,
        owner_user_id=owner,
        version=2,
        row_ids={row.id},
        decision="not_duplicate",
        match_transaction_id="csv-row:53",
    )
    resolved = store._rows[session_id][0]
    assert resolved.duplicate["decision"] == "not_duplicate"
    assert all(
        match.get("decision") == "not_duplicate"
        for match in resolved.duplicate["matches"]
    )
