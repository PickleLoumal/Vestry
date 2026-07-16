from __future__ import annotations

from vestry.ledger.integrity import LEDGER_INTEGRITY_CHECKS


def test_integrity_checks_are_tenant_scoped_and_named_uniquely() -> None:
    codes = [check.code for check in LEDGER_INTEGRITY_CHECKS]

    assert len(codes) == len(set(codes))
    assert all(":ledger_id" in check.query for check in LEDGER_INTEGRITY_CHECKS)


def test_integrity_checks_cover_professional_accounting_invariants() -> None:
    codes = {check.code for check in LEDGER_INTEGRITY_CHECKS}

    assert {
        "transaction_without_journal",
        "transaction_account_currency_mismatch",
        "transaction_uses_parent_category",
        "linked_journal_not_posted",
        "posting_account_currency_mismatch",
        "transfer_posting_shape_invalid",
        "credit_card_due_date_not_after_closing",
        "installment_contract_total_mismatch",
        "duplicate_transaction_external_ref",
    } <= codes


def test_card_integrity_requires_ordering_without_a_global_grace_period() -> None:
    checks = {check.code: check for check in LEDGER_INTEGRITY_CHECKS}
    check = checks["credit_card_due_date_not_after_closing"]
    normalized = " ".join(check.query.lower().split())

    assert "statement.due_date <= statement.closing_date" in normalized
    assert "+ 21" not in normalized
    assert "grace_period" not in check.code


def test_integrity_check_queries_expose_entity_and_details() -> None:
    for check in LEDGER_INTEGRITY_CHECKS:
        normalized = " ".join(check.query.lower().split())
        assert "entity_id" in normalized
        assert "details" in normalized
        assert check.severity in {"critical", "warning"}
