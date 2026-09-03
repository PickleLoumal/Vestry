from __future__ import annotations

from datetime import date

from vestry.ledger.subscription_recurrence import (
    SubscriptionPauseInterval,
    SubscriptionScheduleRevision,
    SubscriptionScheduleRule,
    project_occurrences,
    project_schedule,
)


def _revision(
    revision_id: str,
    *,
    effective_from: date,
    effective_until: date | None,
) -> SubscriptionScheduleRevision:
    return SubscriptionScheduleRevision(
        revision_id=revision_id,
        effective_from=effective_from,
        effective_until=effective_until,
        timezone="Asia/Shanghai",
        rule=SubscriptionScheduleRule(frequency="monthly"),
    )


def test_schedule_change_replaces_future_occurrence_without_rewriting_history() -> None:
    revisions = (
        _revision(
            "day-3",
            effective_from=date(2026, 5, 3),
            effective_until=date(2026, 8, 20),
        ),
        _revision(
            "day-20",
            effective_from=date(2026, 8, 20),
            effective_until=None,
        ),
    )
    paid = {
        "subscription:codex:day-3:2026-05-03",
        "subscription:codex:day-3:2026-06-03",
        "subscription:codex:day-3:2026-07-03",
        "subscription:codex:day-3:2026-08-03",
    }

    projection = project_schedule(
        subscription_id="codex",
        revisions=revisions,
        posted_occurrence_keys=paid,
        as_of=date(2026, 8, 19),
    )

    assert projection.outstanding == ()
    assert projection.next_due.due_date == date(2026, 8, 20)
    assert projection.next_due.schedule_revision_id == "day-20"


def test_calendar_rule_clamps_day_31_to_each_month_end() -> None:
    day_31 = SubscriptionScheduleRevision(
        revision_id="day-31",
        effective_from=date(2026, 1, 31),
        effective_until=None,
        timezone="Asia/Shanghai",
        rule=SubscriptionScheduleRule(frequency="monthly"),
    )

    assert [
        item.due_date
        for item in project_occurrences(
            subscription_id="a",
            revisions=(day_31,),
            start=date(2026, 1, 1),
            end=date(2026, 4, 30),
        )
    ] == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
        date(2026, 4, 30),
    ]


def test_pause_interval_suppresses_occurrences_without_catch_up() -> None:
    revision = _revision(
        "monthly",
        effective_from=date(2026, 1, 3),
        effective_until=None,
    )

    occurrences = project_occurrences(
        subscription_id="sub",
        revisions=(revision,),
        start=date(2026, 1, 1),
        end=date(2026, 5, 31),
        pauses=(
            SubscriptionPauseInterval(
                paused_from=date(2026, 2, 1),
                resumed_on=date(2026, 4, 10),
            ),
        ),
    )

    assert [item.due_date for item in occurrences] == [
        date(2026, 1, 3),
        date(2026, 5, 3),
    ]


def test_yearly_leap_day_keeps_original_rule_intent() -> None:
    revision = SubscriptionScheduleRevision(
        revision_id="leap",
        effective_from=date(2024, 2, 29),
        effective_until=None,
        timezone="Asia/Shanghai",
        rule=SubscriptionScheduleRule(
            frequency="yearly",
            month_of_year=2,
        ),
    )

    assert [
        item.due_date
        for item in project_occurrences(
            subscription_id="sub",
            revisions=(revision,),
            start=date(2024, 1, 1),
            end=date(2028, 12, 31),
        )
    ] == [
        date(2024, 2, 29),
        date(2025, 2, 28),
        date(2026, 2, 28),
        date(2027, 2, 28),
        date(2028, 2, 29),
    ]
