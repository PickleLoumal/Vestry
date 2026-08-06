from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

import pytest

from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.matching import ExistingTransaction
from vestry.imports.recurring import (
    create_csv_recurring_proposals,
    detect_deterministic_subscription_candidates,
    normalize_recurring_review,
    recurring_candidate_id,
    recurring_review_confirmed_fields,
    recurring_review_is_complete,
)


def test_recurring_review_requires_explicit_canonical_confirmations() -> None:
    candidate = {
        "merchant": "Laptop plan",
        "payment_amount": "1000",
        "installment_count": 12,
        "currency": "HKD",
        "row_indexes": [0],
    }
    candidate_id = recurring_candidate_id("installment", candidate)
    mapping = {"candidate_proposals": {"installments": [candidate]}}

    legacy_atomic_review = {
        "classification": "installment",
        "details": {
            "amount_basis": "repayment_per_period",
            "amount": "1000",
            "fee_basis": "none",
            "frequency": "monthly",
            "installments_total": 12,
            "installments_paid": 1,
        },
    }
    assert recurring_review_confirmed_fields(legacy_atomic_review) == ()
    assert recurring_review_is_complete(legacy_atomic_review) is False

    with pytest.raises(TypeError):
        normalize_recurring_review(
            mapping=mapping,
            candidate_id=candidate_id,
            classification="installment",
            details={},
        )
    with pytest.raises(ValueError, match="unique"):
        normalize_recurring_review(
            mapping=mapping,
            candidate_id=candidate_id,
            classification="installment",
            details={},
            confirmed_fields=("recurring_type", "recurring_type"),
        )
    with pytest.raises(ValueError, match="canonical"):
        normalize_recurring_review(
            mapping=mapping,
            candidate_id=candidate_id,
            classification="installment",
            details={},
            confirmed_fields=("recurring_type", "installment_amount"),
        )
    with pytest.raises(ValueError, match="installment_amount"):
        normalize_recurring_review(
            mapping=mapping,
            candidate_id=candidate_id,
            classification="installment",
            details={"installment_amount": "1000"},
            confirmed_fields=("recurring_type",),
        )


async def test_confirmed_subscriptions_import_without_second_review() -> None:
    calls: list[tuple[str, dict, str, str]] = []

    async def subscription_handler(
        arguments: dict,
        *,
        session_id: str,
        actor: str,
    ) -> dict:
        calls.append(("subscription", arguments, session_id, actor))
        return {"subscription": {"id": "sub-netflix"}, "created": True}

    async def installment_handler(
        arguments: dict,
        *,
        session_id: str,
        actor: str,
    ) -> dict:
        calls.append(("installment", arguments, session_id, actor))
        return {
            "proposal_group": {
                "group_id": "grp_installment",
                "kind": "create_installment",
                "title": "1 installment ready",
                "status": "pending",
                "items": [{}],
            }
        }

    now = datetime.now(timezone.utc)
    import_id = UUID("00000000-0000-0000-0000-000000000111")
    session = CsvImportSession(
        id=import_id,
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000222"),
        status=CsvImportStatus.COMMITTED,
        filename="statement.csv",
        content_type="text/csv",
        file_size_bytes=100,
        file_sha256="a" * 64,
        schema_fingerprint="b" * 64,
        encoding="utf-8",
        delimiter=",",
        header_row=0,
        version=1,
        progress=CsvImportProgress(stage="committed", completed=1, total=1),
        task_id=None,
        counts={"total": 1, "included": 1, "committed": 1},
        mapping={
            "candidate_proposals": {
                "subscriptions": [
                    {
                        "merchant": "Netflix",
                        "cadence": "monthly",
                        "amount": "88",
                        "currency": "HKD",
                        "row_indexes": [0],
                        "confidence": 0.91,
                    }
                ],
                "installments": [
                    {
                        "merchant": "MacBook",
                        "payment_amount": "1000",
                        "total_amount": "12000",
                        "installment_count": 12,
                        "currency": "HKD",
                        "row_indexes": [0],
                        "confidence": 0.82,
                    }
                ],
            }
        },
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    row = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000333"),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Netflix",
            "amount": 88,
            "currency": "HKD",
            "account": {"id": "00000000-0000-0000-0000-000000000444"},
            "category": {"id": "00000000-0000-0000-0000-000000000555"},
        },
        confidence=0.9,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=UUID("00000000-0000-0000-0000-000000000666"),
    )
    subscription_candidate = session.mapping["candidate_proposals"]["subscriptions"][0]
    installment_candidate = session.mapping["candidate_proposals"]["installments"][0]
    session = replace(
        session,
        mapping={
            **session.mapping,
            "recurring_reviews": {
                recurring_candidate_id("subscription", subscription_candidate): {
                    "classification": "subscription",
                    "confirmed_fields": ["recurring_type", "schedule"],
                    "details": {
                        "name": "Netflix Family",
                        "amount": "88",
                        "currency": "HKD",
                        "schedule": {
                            "frequency": "monthly",
                            "effective_from": "2026-07-01",
                            "timezone": "Asia/Hong_Kong",
                            "day_mode": "day_of_month",
                            "day_of_month": 1,
                        },
                    },
                },
                recurring_candidate_id("installment", installment_candidate): {
                    "classification": "installment",
                    "confirmed_fields": [
                        "recurring_type",
                        "frequency",
                        "amount_basis",
                        "amount",
                        "fee_basis",
                        "fee_amount",
                        "installments_total",
                        "installments_paid",
                    ],
                    "details": {
                        "name": "MacBook Air and LG 4k",
                        "currency": "HKD",
                        "frequency": "monthly",
                        "installments_total": 12,
                        "installments_paid": 4,
                        "amount_basis": "principal_total",
                        "amount": "11400",
                        "fee_basis": "total",
                        "fee_amount": "600",
                        "start_date": "2026-03-01",
                    },
                },
            },
        },
    )

    result = await create_csv_recurring_proposals(
        session=session,
        rows_by_number={1: row},
        handlers={
            "create_subscription": subscription_handler,
            "propose_installment": installment_handler,
        },
    )

    assert [value[0] for value in calls] == ["subscription", "installment"]
    assert calls[0][1]["action"] == "create"
    assert calls[0][1]["name"] == "Netflix Family"
    assert calls[0][1]["account_id"].endswith("444")
    assert calls[0][1]["auto_post"] is True
    assert calls[1][1]["installments_total"] == 12
    assert calls[1][1]["installments_paid"] == 4
    assert calls[1][1]["amount_basis"] == "principal_total"
    assert calls[1][1]["amount"] == "11400"
    assert calls[1][1]["fee_basis"] == "total"
    assert calls[1][1]["fee_amount"] == "600"
    assert calls[1][1]["start_date"] == "2026-03-01"
    assert calls[1][1]["tags"] == ["Fixed Expenses"]
    assert all(value[2] == f"csv-import:{import_id}" for value in calls)
    assert all(value[3] == "owner-1" for value in calls)
    assert [group["group_id"] for group in result.proposal_groups] == [
        "grp_installment"
    ]
    assert result.warnings == ()

    calls.clear()
    excluded_result = await create_csv_recurring_proposals(
        session=session,
        rows_by_number={
            1: replace(row, decision="exclude", transaction_id=None),
        },
        handlers={
            "create_subscription": subscription_handler,
            "propose_installment": installment_handler,
        },
    )

    assert calls == []
    assert excluded_result.proposal_groups == ()

    calls.clear()
    fallback_candidate = {
        "merchant": "Netflix",
        "cadence": "monthly",
        "amount": "88",
        "currency": "HKD",
        "row_indexes": [0, 1],
        "confidence": 0.91,
    }
    fallback_session = replace(
        session,
        mapping={
            "candidate_proposals": {
                "subscriptions": [fallback_candidate],
                "installments": [],
            },
            "recurring_reviews": {
                recurring_candidate_id("subscription", fallback_candidate): {
                    "classification": "subscription",
                    "confirmed_fields": ["recurring_type", "schedule"],
                    "details": {
                        "name": "Netflix",
                        "amount": "88",
                        "currency": "HKD",
                        "schedule": {
                            "frequency": "monthly",
                            "effective_from": "2026-07-01",
                            "timezone": "Asia/Hong_Kong",
                            "day_mode": "day_of_month",
                            "day_of_month": 1,
                        },
                    },
                }
            },
        },
    )
    fallback_row = replace(
        row,
        id=UUID("00000000-0000-0000-0000-000000000334"),
        row_number=2,
        transaction_id=UUID("00000000-0000-0000-0000-000000000667"),
        normalized_data={**row.normalized_data, "transaction_type": "expense"},
    )
    fallback_result = await create_csv_recurring_proposals(
        session=fallback_session,
        rows_by_number={
            1: replace(row, decision="exclude", transaction_id=None),
            2: fallback_row,
        },
        handlers={"create_subscription": subscription_handler},
    )

    assert [value[0] for value in calls] == ["subscription"]
    assert fallback_result.proposal_groups == ()

    first_candidate = {
        "merchant": "Broken subscription",
        "cadence": "monthly",
        "amount": "88",
        "currency": "HKD",
        "row_indexes": [0],
        "confidence": 0.91,
    }
    second_candidate = {
        **first_candidate,
        "merchant": "Healthy subscription",
    }
    isolated_session = replace(
        session,
        mapping={
            "candidate_proposals": {
                "subscriptions": [first_candidate, second_candidate],
                "installments": [],
            },
            "recurring_reviews": {
                recurring_candidate_id("subscription", candidate): {
                    "classification": "subscription",
                    "confirmed_fields": ["recurring_type", "schedule"],
                    "details": {
                        "name": candidate["merchant"],
                        "amount": "88",
                        "currency": "HKD",
                        "schedule": {
                            "frequency": "monthly",
                            "effective_from": "2026-07-01",
                            "timezone": "Asia/Hong_Kong",
                            "day_mode": "day_of_month",
                            "day_of_month": 1,
                        },
                    },
                }
                for candidate in (first_candidate, second_candidate)
            },
        },
    )

    async def isolated_subscription_handler(
        arguments: dict,
        *,
        session_id: str,
        actor: str,
    ) -> dict:
        del session_id, actor
        name = arguments["name"]
        if name == "Broken subscription":
            raise ValueError("bad candidate")
        return {"subscription": {"id": "sub-healthy"}, "created": True}

    isolated_result = await create_csv_recurring_proposals(
        session=isolated_session,
        rows_by_number={1: row},
        handlers={"create_subscription": isolated_subscription_handler},
    )

    assert isolated_result.proposal_groups == ()
    assert isolated_result.warnings == (
        "Broken subscription could not be imported as a subscription: bad candidate",
    )


def test_deterministic_subscription_detection_uses_cadence_and_stable_amounts() -> None:
    def row(row_number: int, booked_on: str, amount: float = 88) -> CsvImportRow:
        return CsvImportRow(
            id=UUID(int=row_number),
            row_number=row_number,
            raw_data={},
            normalized_data={
                "date": booked_on,
                "description": "Netflix Premium",
                "amount": amount,
                "currency": "HKD",
                "transaction_type": "expense",
                "account": {"id": "account-1", "name": "Daily card"},
                "category": {"id": "category-1", "name": "Streaming"},
            },
            confidence=1,
            decision="include",
            issues=(),
            duplicate=None,
            relationship=None,
            fingerprint=None,
            transaction_id=None,
        )

    candidates = detect_deterministic_subscription_candidates(
        (
            row(1, "2026-01-12"),
            row(2, "2026-02-12"),
            row(3, "2026-03-12"),
        )
    )

    assert len(candidates) == 1
    assert candidates[0]["merchant"] == "Netflix Premium"
    assert candidates[0]["cadence"] == "monthly"
    assert candidates[0]["row_indexes"] == [2, 1, 0]
    assert candidates[0]["evidence"]["occurrences"] == 3
    assert candidates[0]["confidence"] >= 0.9


def test_deterministic_subscription_detection_can_join_ledger_history() -> None:
    imported = CsvImportRow(
        id=UUID(int=1),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-03-12",
            "description": "Spotify Premium 987654",
            "amount": 19.41,
            "currency": "CNY",
            "transaction_type": "expense",
            "account": {"id": "account-1", "name": "Daily card"},
            "category": {"id": "category-1", "name": "Streaming"},
        },
        confidence=1,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )
    history = (
        ExistingTransaction(
            transaction_id="transaction-1",
            account_id="account-1",
            booked_on=date(2026, 1, 12),
            amount=Decimal("19.41"),
            currency="CNY",
            description="Spotify Premium 123456",
        ),
        ExistingTransaction(
            transaction_id="transaction-2",
            account_id="account-1",
            booked_on=date(2026, 2, 12),
            amount=Decimal("19.41"),
            currency="CNY",
            description="Spotify Premium 456789",
        ),
    )

    candidates = detect_deterministic_subscription_candidates(
        (imported,), historical_transactions=history
    )

    assert len(candidates) == 1
    assert candidates[0]["cadence"] == "monthly"
    assert candidates[0]["row_indexes"] == [0]


def test_deterministic_subscription_detection_rejects_unstable_amounts() -> None:
    rows = tuple(
        CsvImportRow(
            id=UUID(int=index),
            row_number=index,
            raw_data={},
            normalized_data={
                "date": booked_on,
                "description": "One-off lunch",
                "amount": amount,
                "currency": "HKD",
                "transaction_type": "expense",
                "account": {"id": "account-1", "name": "Daily card"},
            },
            confidence=1,
            decision="include",
            issues=(),
            duplicate=None,
            relationship=None,
            fingerprint=None,
            transaction_id=None,
        )
        for index, (booked_on, amount) in enumerate(
            (("2026-01-01", 80), ("2026-02-01", 120)), start=1
        )
    )

    assert detect_deterministic_subscription_candidates(rows) == ()


def test_two_occurrences_need_an_explicit_recurring_signal() -> None:
    def row(row_number: int, booked_on: str, category: str) -> CsvImportRow:
        return CsvImportRow(
            id=UUID(int=row_number),
            row_number=row_number,
            raw_data={"Category": category},
            normalized_data={
                "date": booked_on,
                "description": "Corner cafe",
                "amount": 42,
                "currency": "HKD",
                "transaction_type": "expense",
                "account": {"id": "account-1", "name": "Daily card"},
                "category": {"id": "category-1", "name": category, "path": [category]},
            },
            confidence=1,
            decision="include",
            issues=(),
            duplicate=None,
            relationship=None,
            fingerprint=None,
            transaction_id=None,
        )

    assert (
        detect_deterministic_subscription_candidates(
            (row(1, "2026-01-12", "Dining"), row(2, "2026-02-12", "Dining"))
        )
        == ()
    )

    candidates = detect_deterministic_subscription_candidates(
        (
            row(1, "2026-01-12", "App subscription"),
            row(2, "2026-02-12", "App subscription"),
        )
    )
    assert len(candidates) == 1
    assert candidates[0]["evidence"]["semantic_signal"] is True
