from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import uuid4

from vestry.ledger.subscription_recurrence import (
    compute_next_due_date,
    due_unposted_occurrences,
)


def test_monthly_anchor_next_due_prefers_earliest_unposted_due_occurrence() -> None:
    subscription_id = str(uuid4())
    created_at = datetime(2026, 4, 15, tzinfo=timezone.utc)
    anchor = date(2026, 5, 3)
    as_of = date(2026, 5, 27)

    assert (
        compute_next_due_date(
            subscription_id=subscription_id,
            billing_anchor_date=anchor,
            frequency="monthly",
            created_at=created_at,
            existing_external_refs=set(),
            as_of=as_of,
        )
        == date(2026, 5, 3)
    )

    assert (
        compute_next_due_date(
            subscription_id=subscription_id,
            billing_anchor_date=anchor,
            frequency="monthly",
            created_at=created_at,
            existing_external_refs={f"subscription:{subscription_id}:2026-05-03"},
            as_of=as_of,
        )
        == date(2026, 6, 3)
    )


def test_monthly_anchor_backfills_due_unposted_occurrences_without_duplicates() -> None:
    subscription_id = str(uuid4())
    created_at = datetime(2026, 2, 20, tzinfo=timezone.utc)
    anchor = date(2026, 5, 3)
    as_of = date(2026, 5, 27)

    assert due_unposted_occurrences(
        subscription_id=subscription_id,
        billing_anchor_date=anchor,
        frequency="monthly",
        created_at=created_at,
        existing_external_refs=set(),
        as_of=as_of,
    ) == [date(2026, 3, 3), date(2026, 4, 3), date(2026, 5, 3)]

    assert due_unposted_occurrences(
        subscription_id=subscription_id,
        billing_anchor_date=anchor,
        frequency="monthly",
        created_at=created_at,
        existing_external_refs={f"subscription:{subscription_id}:2026-04-03"},
        as_of=as_of,
    ) == [date(2026, 3, 3), date(2026, 5, 3)]


def test_recent_backdated_anchor_is_due_on_creation_day() -> None:
    subscription_id = str(uuid4())
    created_at = datetime(2026, 7, 6, tzinfo=timezone.utc)
    anchor = date(2026, 7, 3)
    as_of = date(2026, 7, 6)

    assert due_unposted_occurrences(
        subscription_id=subscription_id,
        billing_anchor_date=anchor,
        frequency="monthly",
        created_at=created_at,
        existing_external_refs=set(),
        as_of=as_of,
    ) == [date(2026, 7, 3)]

    assert (
        compute_next_due_date(
            subscription_id=subscription_id,
            billing_anchor_date=anchor,
            frequency="monthly",
            created_at=created_at,
            existing_external_refs=set(),
            as_of=as_of,
        )
        == date(2026, 7, 3)
    )


def test_old_anchor_phase_does_not_backfill_before_created_date() -> None:
    subscription_id = str(uuid4())
    created_at = datetime(2026, 6, 10, tzinfo=timezone.utc)
    anchor = date(2026, 5, 3)
    as_of = date(2026, 6, 30)

    assert due_unposted_occurrences(
        subscription_id=subscription_id,
        billing_anchor_date=anchor,
        frequency="monthly",
        created_at=created_at,
        existing_external_refs=set(),
        as_of=as_of,
    ) == []

    assert (
        compute_next_due_date(
            subscription_id=subscription_id,
            billing_anchor_date=anchor,
            frequency="monthly",
            created_at=created_at,
            existing_external_refs=set(),
            as_of=as_of,
        )
        == date(2026, 7, 3)
    )
