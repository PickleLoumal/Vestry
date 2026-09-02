from __future__ import annotations

from uuid import UUID

from vestry.imports.contracts import CsvImportRow
from vestry.imports.ledger_precheck import (
    apply_ledger_precheck,
    ledger_precheck_issues,
    ledger_rejected_issue,
    refresh_ledger_precheck_issues,
)


def _row(normalized_data: dict, **overrides) -> CsvImportRow:
    defaults = dict(
        id=UUID(int=1),
        row_number=1,
        raw_data={},
        normalized_data=normalized_data,
        confidence=1.0,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )
    defaults.update(overrides)
    return CsvImportRow(**defaults)


def test_zero_minor_unit_currency_rejects_decimal_amounts() -> None:
    issues = ledger_precheck_issues(
        {"amount": 19.41, "currency": "JPY", "date": "2026-07-01"}
    )

    assert [issue["code"] for issue in issues] == ["amount_precision"]
    assert "JPY supports 0 decimal places" in issues[0]["message"]
    assert issues[0]["field"] == "amount"


def test_zero_minor_unit_currency_accepts_integral_amounts() -> None:
    assert ledger_precheck_issues({"amount": 1_500, "currency": "JPY"}) == ()
    # 68.00 carries decimal digits but is an exact integral value.
    assert ledger_precheck_issues({"amount": 68.00, "currency": "JPY"}) == ()
    assert ledger_precheck_issues({"amount": 42.5, "currency": "HKD"}) == ()


def test_settled_amount_precision_checked_against_settled_currency() -> None:
    issues = ledger_precheck_issues(
        {
            "amount": 2_477.40,
            "currency": "HKD",
            "settled_amount": 49_999.99,
            "settled_currency": "JPY",
        }
    )

    assert [issue["code"] for issue in issues] == ["amount_precision"]
    assert issues[0]["field"] == "settled_amount"


def test_unsupported_currency_is_flagged() -> None:
    issues = ledger_precheck_issues({"amount": 10, "currency": "ZZZ"})

    assert [issue["code"] for issue in issues] == ["unsupported_currency"]
    assert "ZZZ" in issues[0]["message"]


def test_apply_ledger_precheck_attaches_issues_without_changing_decision() -> None:
    bad = _row({"amount": 19.41, "currency": "JPY"})
    good = _row({"amount": 42.5, "currency": "HKD"}, id=UUID(int=2), row_number=2)
    excluded = _row(
        {"amount": 19.41, "currency": "JPY"},
        id=UUID(int=3),
        row_number=3,
        decision="exclude",
    )

    rows, blocked = apply_ledger_precheck([bad, good, excluded])

    assert blocked == 1
    # Decision stays include — the issue alone puts the row in "to review".
    assert rows[0].decision == "include"
    assert rows[0].issues[0]["code"] == "amount_precision"
    assert rows[1].decision == "include"
    assert rows[1].issues == ()
    assert rows[2].decision == "exclude"
    assert rows[2].issues == ()


def test_refresh_clears_stale_precheck_and_ledger_rejected_issues() -> None:
    stale = _row(
        {"amount": 100, "currency": "JPY"},
        issues=(
            {
                "code": "amount_precision",
                "message": "JPY supports 0 decimal places…",
                "field": "amount",
            },
            ledger_rejected_issue("JPY supports 0 minor units"),
            {"code": "possible_duplicate", "message": "Similar", "field": "duplicate"},
        ),
    )

    refreshed = refresh_ledger_precheck_issues(stale)

    assert [issue["code"] for issue in refreshed.issues] == ["possible_duplicate"]


def test_ledger_rejection_does_not_expose_internal_exception_detail() -> None:
    internal_detail = (
        "account not found while executing SELECT * FROM accounts "
        "with password=super-secret"
    )

    issue = ledger_rejected_issue(RuntimeError(internal_detail))

    assert issue["reason_code"] == "account_not_found"
    assert internal_detail not in issue["message"]
    assert "super-secret" not in issue["message"]
    assert issue["message"] == (
        "Import failed for this row: Choose an account that still exists, "
        "then approve again."
    )
