"""Status checklist / To review predicates for CSV import rows."""

from __future__ import annotations

from uuid import uuid4

from vestry.imports.contracts import CsvImportRow
from vestry.imports.row_readiness import (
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
            "description": "转账备注：微信转账",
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


def test_category_present_marks_ready() -> None:
    row = _row(
        normalized_data={
            "date": "2026-07-01",
            "amount": 50.0,
            "currency": "CNY",
            "account": {"id": str(uuid4()), "name": "零钱"},
            "category": {"id": str(uuid4()), "name": "Refunds", "path": ["Income", "Refunds"]},
            "transaction_type": "income",
        }
    )
    assert row_readiness_complete(row) is True
    assert row_needs_status_review(row) is False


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
