"""Status checklist / To review predicates for CSV import rows."""

from __future__ import annotations

from uuid import uuid4

from vestry.imports.contracts import CsvImportRow
from vestry.imports.row_readiness import (
    compute_row_readiness,
    count_rows_to_review,
    row_needs_status_review,
    row_readiness_complete,
)


def _row(**overrides: object) -> CsvImportRow:
    base = {
        "id": uuid4(),
        "row_number": 1,
        "raw_data": {},
        "normalized_data": {
            "date": "2026-07-01",
            "amount": 50.0,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "transaction_type": "income",
            "description": "转账备注: 微信转账",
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


def test_missing_category_keeps_non_transfer_incomplete() -> None:
    row = _row()
    assert row_readiness_complete(row) is False
    assert row_needs_status_review(row) is True
    readiness = compute_row_readiness(row)
    assert {"code": "missing_category", "label": "a category"} in readiness["blockers"]
    category_item = next(
        item for item in readiness["checklist"] if item["id"] == "category"
    )
    assert category_item["done"] is False


def test_category_present_marks_ready() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 50.0,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "category": {
                "id": str(uuid4()),
                "name": "Refunds",
                "path": ["Income", "Refunds"],
            },
            "transaction_type": "income",
        }
    )
    assert row_readiness_complete(row) is True
    assert row_needs_status_review(row) is False


def test_category_type_mismatch_keeps_row_in_review() -> None:
    """An income row must not reach commit with an expense category snapshot."""

    row = _row(
        normalized_data={
            "date": "2026-03-03",
            "amount": 60.0,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "工商银行"},
            "category": {
                "id": str(uuid4()),
                "name": "转账",
                "path": ["转账"],
                "type": "expense",
            },
            "transaction_type": "income",
        }
    )

    readiness = compute_row_readiness(row)

    assert readiness["complete"] is False
    assert {
        "code": "category_type_mismatch",
        "label": "an income category",
    } in readiness["blockers"]
    category_item = next(
        item for item in readiness["checklist"] if item["id"] == "category"
    )
    assert category_item["done"] is False


def test_parent_category_requires_a_leaf_before_import() -> None:
    row = _row(
        normalized_data={
            "date": "2026-03-03",
            "amount": 16.99,
            "currency": "USD",
            "account": {"id": str(uuid4()), "name": "Card"},
            "category": {
                "name": "App 订阅",
                "path": ["App 订阅"],
                "type": "expense",
                "source_value": "App 订阅",
            },
            "transaction_type": "expense",
        },
        issues=(
            {
                "code": "source_parent_category_requires_leaf",
                "message": "Choose a leaf category under App 订阅.",
                "field": "category",
            },
        ),
    )

    readiness = compute_row_readiness(row)

    assert readiness["complete"] is False
    assert {
        "code": "source_parent_category_requires_leaf",
        "label": "a leaf category",
    } in readiness["blockers"]


def test_decision_never_gates_review_only_readiness_does() -> None:
    """Include/exclude is an action, not a review state — a Status-complete
    row needs no review regardless of its decision (legacy "pending" rows
    are normalized to include at read time)."""
    row = _row(
        decision="pending",
        normalized_data={
            "date": "2026-07-01",
            "amount": 50.0,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "category": {
                "id": str(uuid4()),
                "name": "Refunds",
                "path": ["Income", "Refunds"],
            },
            "transaction_type": "income",
        },
    )
    assert row_readiness_complete(row) is True
    assert row_needs_status_review(row) is False
    assert count_rows_to_review([row]) == 0


def test_excluded_rows_are_not_to_review_even_if_incomplete() -> None:
    row = _row(decision="exclude")
    assert row_needs_status_review(row) is False


def test_included_without_category_counts_toward_to_review() -> None:
    incomplete = _row(decision="include")
    complete = _row(
        decision="include",
        normalized_data={
            "date": "2026-07-01",
            "amount": 24.9,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "category": {"id": str(uuid4()), "name": "Food"},
            "transaction_type": "expense",
        },
    )
    assert count_rows_to_review([incomplete, complete]) == 1


def test_transfer_does_not_require_category() -> None:
    source_id = str(uuid4())
    dest_id = str(uuid4())
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 100.0,
            "currency": "CNY",
            "account": {"id": source_id, "name": "A"},
            "counter_account": {"id": dest_id, "name": "B"},
            "transaction_type": "transfer",
        }
    )
    assert row_readiness_complete(row) is True


def test_invalid_executed_fx_rate_is_an_fx_readiness_blocker() -> None:
    source_id = str(uuid4())
    destination_id = str(uuid4())
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 100.0,
            "currency": "CNY",
            "account": {"id": source_id, "name": "A"},
            "counter_account": {"id": destination_id, "name": "B"},
            "transaction_type": "transfer",
        },
        issues=(
            {
                "code": "invalid_executed_fx_rate",
                "field": "executed_fx_rate",
                "message": "The executed FX rate must be greater than zero.",
            },
        ),
    )

    readiness = compute_row_readiness(row)

    assert readiness["complete"] is False
    assert {"code": "fx_settlement", "label": "valid FX settlement details"} in (
        readiness["blockers"]
    )
    assert {"id": "fx", "label": "FX settlement", "done": False} in readiness[
        "checklist"
    ]
