from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Literal
from uuid import uuid4

import pytest

from vestry.imports.contracts import CsvImportRow
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.review_action_engine import apply_row_review_action
from vestry.imports.review_actions import (
    AccountReference,
    CategoryReference,
    ClassifyRowAction,
)

_CONFIRMATION_REQUIRED = {
    "code": "semantic_confirmation_required",
    "message": "Confirm the inferred transaction type.",
    "field": "transaction_type",
}


def _row() -> CsvImportRow:
    return CsvImportRow(
        id=uuid4(),
        row_number=17,
        raw_data={"Description": "Client payment"},
        normalized_data={
            "date": "2026-08-04",
            "description": "Client payment",
            "amount": "9007199254740993.01",
            "currency": "CNY",
            "currency_confirmed": True,
            "transaction_type": "unknown",
        },
        confidence=0.5,
        decision="include",
        issues=(_CONFIRMATION_REQUIRED,),
        duplicate=None,
        relationship={
            "status": "needs_confirmation",
            "classification": "unknown",
            "reason": "Unsigned source row.",
        },
        fingerprint=None,
        transaction_id=None,
    )


def _classification_action(
    transaction_type: Literal["expense", "income", "transfer"],
) -> ClassifyRowAction:
    source = AccountReference(
        reference_kind="existing_account",
        id="source",
        name="Source",
        currency="CNY",
    )
    if transaction_type == "transfer":
        return ClassifyRowAction(
            kind="classify_row",
            transaction_type=transaction_type,
            source_account=source,
            destination_account=AccountReference(
                reference_kind="existing_account",
                id="destination",
                name="Destination",
                currency="CNY",
            ),
        )
    return ClassifyRowAction(
        kind="classify_row",
        transaction_type=transaction_type,
        source_account=source,
        category=CategoryReference(
            reference_kind="existing_category",
            id=f"{transaction_type}-category",
            name=f"{transaction_type.title()} category",
            path=(transaction_type.title(),),
            transaction_type=transaction_type,
        ),
    )


def _accepted_transfer() -> CsvImportRow:
    return apply_row_review_action(
        _row(),
        _classification_action("transfer"),
        mapping={},
    )


@pytest.mark.parametrize("transaction_type", ["expense", "income", "transfer"])
def test_semantic_classification_acceptance_stores_an_exact_confirmation_basis(
    transaction_type: Literal["expense", "income", "transfer"],
) -> None:
    projected = apply_row_review_action(
        _row(),
        _classification_action(transaction_type),
        mapping={},
    )

    confirmation_basis = projected.relationship["confirmation_basis"]
    assert confirmation_basis == {
        "version": "csv-semantic-confirmation-v1",
        "description": "Client payment",
        "amount": "9007199254740993.01",
        "currency": "CNY",
        "source_account": projected.normalized_data.get("account"),
        "destination_account": projected.normalized_data.get("counter_account"),
        "category": projected.normalized_data.get("category"),
        "transaction_type": transaction_type,
    }
    assert len(projected.relationship["confirmation_fingerprint"]) == 64
    assert projected.relationship["confirmation_issue"] == _CONFIRMATION_REQUIRED
    assert projected.relationship["status"] == "review_confirmed"
    assert not any(
        issue.get("code") == "semantic_confirmation_required"
        for issue in projected.issues
    )

    assert reconcile_row_issues(projected) == projected


@pytest.mark.parametrize(
    ("field", "changed_value"),
    [
        ("description", "Changed description"),
        ("amount", "9007199254740993.02"),
        ("currency", "USD"),
        (
            "account",
            {"id": "other-source", "name": "Other source", "currency": "CNY"},
        ),
        (
            "counter_account",
            {
                "id": "other-destination",
                "name": "Other destination",
                "currency": "CNY",
            },
        ),
        (
            "category",
            {
                "id": "new-category",
                "name": "New category",
                "path": ["Expense", "New category"],
                "type": "expense",
            },
        ),
        ("transaction_type", "income"),
    ],
)
def test_changing_a_semantic_basis_fact_invalidates_confirmation_and_restores_review(
    field: str,
    changed_value: object,
) -> None:
    confirmed = _accepted_transfer()

    reconciled = reconcile_row_issues(
        replace(
            confirmed,
            normalized_data={
                **confirmed.normalized_data,
                field: changed_value,
            },
        )
    )

    semantic_issues = [
        issue
        for issue in reconciled.issues
        if issue.get("code") == "semantic_confirmation_required"
    ]
    assert semantic_issues == [_CONFIRMATION_REQUIRED]
    assert reconciled.relationship["status"] == "needs_confirmation"
    assert "confirmation_basis" not in reconciled.relationship
    assert "confirmation_fingerprint" not in reconciled.relationship
    assert "confirmation_issue" not in reconciled.relationship


def test_changing_a_non_semantic_fact_does_not_invalidate_confirmation() -> None:
    confirmed = _accepted_transfer()

    reconciled = reconcile_row_issues(
        replace(
            confirmed,
            normalized_data={
                **confirmed.normalized_data,
                "review_note": "This field is not part of semantic classification.",
            },
        )
    )

    assert reconciled.relationship == confirmed.relationship
    assert not any(
        issue.get("code") == "semantic_confirmation_required"
        for issue in reconciled.issues
    )


def test_decimal_and_string_representations_share_one_confirmation_fingerprint() -> (
    None
):
    confirmed = _accepted_transfer()

    reconciled = reconcile_row_issues(
        replace(
            confirmed,
            normalized_data={
                **confirmed.normalized_data,
                "amount": Decimal("9007199254740993.010"),
            },
        )
    )

    assert reconciled.relationship == confirmed.relationship
    assert not any(
        issue.get("code") == "semantic_confirmation_required"
        for issue in reconciled.issues
    )


@pytest.mark.parametrize(
    ("settled_amount", "issue_remains"),
    [
        ("1e-10000", False),
        ("not-a-number", True),
        ("NaN", True),
        ("0", True),
        ("-0.00000000000000000001", True),
    ],
)
def test_settled_amount_reconciliation_uses_exact_decimal_strings(
    settled_amount: str,
    issue_remains: bool,
) -> None:
    invalid_issue = {
        "code": "invalid_settled_amount",
        "message": "Enter a positive settled amount.",
        "field": "settled_amount",
    }
    row = replace(
        _row(),
        normalized_data={
            "date": "2026-08-04",
            "description": "Transfer",
            "amount": "10",
            "currency": "CNY",
            "transaction_type": "transfer",
            "settled_amount": settled_amount,
        },
        issues=(invalid_issue,),
        relationship=None,
    )

    reconciled = reconcile_row_issues(row)

    assert (invalid_issue in reconciled.issues) is issue_remains
