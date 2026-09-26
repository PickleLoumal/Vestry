from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from vestry.ledger.subscription_recurrence import (
    SubscriptionPauseInterval,
    SubscriptionScheduleRevision,
    project_occurrences,
    project_schedule,
    replace_schedule_revisions,
)


def _revision(
    revision_id: str,
    *,
    effective_from: date,
    effective_until: date | None,
) -> SubscriptionScheduleRevision:
    return SubscriptionScheduleRevision(
        revision_id=revision_id,
        subscription_date=effective_from,
        effective_from=effective_from,
        effective_until=effective_until,
        timezone="Asia/Shanghai",
        frequency="monthly",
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
        posted_due_dates={date.fromisoformat(key.rsplit(":", 1)[1]) for key in paid},
        as_of=date(2026, 8, 19),
    )

    assert projection.outstanding == ()
    assert projection.next_due.due_date == date(2026, 8, 20)
    assert projection.next_due.schedule_revision_id == "day-20"


def test_calendar_rule_clamps_day_31_to_each_month_end() -> None:
    day_31 = SubscriptionScheduleRevision(
        revision_id="day-31",
        subscription_date=date(2026, 1, 31),
        effective_from=date(2026, 1, 31),
        effective_until=None,
        timezone="Asia/Shanghai",
        frequency="monthly",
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


@pytest.mark.parametrize("frequency", ["weekly", "monthly", "quarterly", "yearly"])
def test_replacement_retires_unposted_old_dates_before_the_new_start(frequency):
    old = replace(
        _revision("old", effective_from=date(2026, 8, 2), effective_until=None),
        frequency=frequency,
    )
    new = replace(
        _revision("new", effective_from=date(2027, 10, 20), effective_until=None),
        frequency=frequency,
    )
    revisions = replace_schedule_revisions((old,), new)
    projection = project_schedule(
        subscription_id="codex",
        revisions=revisions,
        posted_due_dates={date(2026, 8, 2)},
        as_of=date(2026, 9, 21),
    )
    assert projection.outstanding == ()
    assert projection.next_due.due_date == new.subscription_date
    assert (
        project_occurrences(
            subscription_id="codex",
            revisions=revisions,
            start=date(2026, 9, 21),
            end=date(2027, 10, 19),
        )
        == ()
    )
    assert revisions[0].revision_id == "old"


def test_codex_monthly_change_skips_october_second_and_stays_idempotent():
    revisions = replace_schedule_revisions(
        (_revision("old", effective_from=date(2026, 8, 2), effective_until=None),),
        _revision("new", effective_from=date(2026, 10, 20), effective_until=None),
    )
    paid = {date(2026, 8, 2), date(2026, 9, 2)}
    for as_of in (date(2026, 9, 21), date(2026, 10, 2)):
        projection = project_schedule(
            subscription_id="codex",
            revisions=revisions,
            posted_due_dates=paid,
            as_of=as_of,
        )
        assert projection.next_due.due_date == date(2026, 10, 20)
        assert projection.outstanding == ()
    paid.add(date(2026, 10, 20))
    projection = project_schedule(
        subscription_id="codex",
        revisions=revisions,
        posted_due_dates=paid,
        as_of=date(2026, 10, 20),
    )
    assert projection.next_due.due_date == date(2026, 11, 20)
    assert projection.outstanding == ()


@pytest.mark.parametrize("open_count", [0, 2])
def test_projection_requires_exactly_one_current_rule(open_count):
    with pytest.raises(ValueError):
        project_schedule(
            subscription_id="sub",
            revisions=tuple(
                _revision(
                    str(index), effective_from=date(2026, 8, 2), effective_until=None
                )
                for index in range(open_count)
            ),
            posted_due_dates=set(),
            as_of=date(2026, 9, 21),
        )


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
        date(2026, 5, 3),
    ]


def test_yearly_leap_day_keeps_original_rule_intent() -> None:
    revision = SubscriptionScheduleRevision(
        revision_id="leap",
        subscription_date=date(2024, 2, 29),
        effective_from=date(2024, 2, 29),
        effective_until=None,
        timezone="Asia/Shanghai",
        frequency="yearly",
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


@pytest.mark.parametrize("frequency", ["monthly", "weekly", "quarterly", "yearly"])
@pytest.mark.parametrize("start_day", [8, 9, 10])
def test_first_due_is_the_selected_start_for_every_frequency(frequency, start_day):
    start = date(2026, 9, start_day)
    rule = SubscriptionScheduleRevision(
        revision_id="new",
        subscription_date=start,
        effective_from=start,
        effective_until=None,
        timezone="Asia/Hong_Kong",
        frequency=frequency,
    )
    projection = project_schedule(
        subscription_id="sub",
        revisions=(rule,),
        posted_due_dates=set(),
        as_of=date(2026, 9, 9),
    )
    assert projection.next_due.due_date == start


def test_same_day_replacement_keeps_paid_date_from_becoming_payable_again():
    start = date(2026, 9, 9)
    old = _revision("paid", effective_from=start, effective_until=None)
    new = _revision("new", effective_from=start, effective_until=None)
    revisions = replace_schedule_revisions((old,), new)
    projection = project_schedule(
        subscription_id="sub",
        revisions=revisions,
        posted_due_dates={start},
        as_of=start,
    )
    assert projection.outstanding == ()
    assert projection.next_due.due_date == date(2026, 10, 9)
    assert revisions[0].revision_id == "paid"


def test_retroactive_restart_replaces_future_rules_without_a_date_gate():
    first = _revision("today", effective_from=date(2026, 9, 9), effective_until=None)
    requested = _revision(
        "yesterday", effective_from=date(2026, 9, 8), effective_until=None
    )
    projection = project_schedule(
        subscription_id="sub",
        revisions=replace_schedule_revisions((first,), requested),
        posted_due_dates=set(),
        as_of=date(2026, 9, 9),
    )
    assert projection.next_due.due_date == date(2026, 9, 8)


@pytest.mark.parametrize(
    "frequency,anchor,expected",
    [
        ("weekly", date(2026, 9, 9), [date(2026, 9, 9), date(2026, 9, 16)]),
        (
            "quarterly",
            date(2025, 11, 30),
            [date(2025, 11, 30), date(2026, 2, 28), date(2026, 5, 30)],
        ),
        (
            "yearly",
            date(2024, 2, 29),
            [date(2024, 2, 29), date(2025, 2, 28), date(2026, 2, 28)],
        ),
    ],
)
def test_every_occurrence_uses_only_subscription_date_and_frequency(
    frequency, anchor, expected
):
    revision = replace(
        _revision("one", effective_from=anchor, effective_until=None),
        frequency=frequency,
    )
    actual = project_occurrences(
        subscription_id="sub", revisions=(revision,), start=anchor, end=expected[-1]
    )
    assert [item.due_date for item in actual] == expected


def test_cutover_boundary_prevents_backfill_without_changing_subscription_date():
    revision = replace(
        _revision("one", effective_from=date(2026, 3, 20), effective_until=None),
        effective_from=date(2026, 9, 9),
    )
    assert (
        project_occurrences(
            subscription_id="sub",
            revisions=(revision,),
            start=date(2026, 3, 20),
            end=date(2026, 9, 9),
        )
        == ()
    )
    fixed = project_schedule(
        subscription_id="sub",
        revisions=(revision,),
        posted_due_dates={date(2026, 9, 1)},
        as_of=date(2026, 9, 9),
    )
    assert fixed.outstanding == ()
    assert fixed.next_due.due_date == date(2026, 9, 20)
    # Ablation: interpreting the anchor as the activation boundary revives March debt.
    ablated = project_schedule(
        subscription_id="sub",
        revisions=(replace(revision, effective_from=revision.subscription_date),),
        posted_due_dates={date(2026, 9, 1)},
        as_of=date(2026, 9, 9),
    )
    assert ablated.outstanding[0].due_date == date(2026, 3, 20)
