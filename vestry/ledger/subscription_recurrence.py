"""Canonical recurrence and occurrence identity for subscriptions."""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal

ScheduleFrequency = Literal["weekly", "monthly", "quarterly", "yearly"]


@dataclass(frozen=True, slots=True)
class SubscriptionScheduleRevision:
    revision_id: str
    subscription_date: date
    effective_from: date
    effective_until: date | None
    timezone: str
    frequency: ScheduleFrequency


@dataclass(frozen=True, slots=True)
class SubscriptionPauseInterval:
    paused_from: date
    resumed_on: date | None


@dataclass(frozen=True, slots=True)
class SubscriptionOccurrence:
    occurrence_key: str
    schedule_revision_id: str
    due_date: date


@dataclass(frozen=True, slots=True)
class SubscriptionScheduleProjection:
    as_of: date
    next_due: SubscriptionOccurrence | None
    outstanding: tuple[SubscriptionOccurrence, ...]


def occurrence_key(
    subscription_id: str,
    schedule_revision_id: str,
    due_date: date,
) -> str:
    return (
        f"subscription:{subscription_id}:{schedule_revision_id}:{due_date.isoformat()}"
    )


def replace_schedule_revisions(
    revisions: Sequence[SubscriptionScheduleRevision],
    replacement: SubscriptionScheduleRevision,
) -> tuple[SubscriptionScheduleRevision, ...]:
    """Replace the billing timeline while retaining every posted revision identity."""
    start = replacement.effective_from
    return (
        *(
            replace(item, effective_until=max(item.effective_from, start))
            if item.effective_until is None or item.effective_until > start
            else item
            for item in revisions
        ),
        replacement,
    )


def project_occurrences(
    *,
    subscription_id: str,
    revisions: Sequence[SubscriptionScheduleRevision],
    start: date,
    end: date,
    pauses: Sequence[SubscriptionPauseInterval] = (),
) -> tuple[SubscriptionOccurrence, ...]:
    # Resume retires every earlier unposted date, including dates before the pause.
    start = max(
        [start] + [item.resumed_on for item in pauses if item.resumed_on is not None]
    )
    if end < start:
        return ()
    ordered = _validated_revisions(revisions)
    occurrences: list[SubscriptionOccurrence] = []
    for revision in ordered:
        revision_start = max(start, revision.effective_from)
        revision_end = min(
            end,
            (revision.effective_until - timedelta(days=1))
            if revision.effective_until is not None
            else end,
        )
        if revision_end < revision_start:
            continue
        current = next_occurrence_on_or_after(
            revision.frequency, revision_start, anchor_date=revision.subscription_date
        )
        while current <= revision_end:
            if not _is_paused(current, pauses):
                occurrences.append(
                    SubscriptionOccurrence(
                        occurrence_key=occurrence_key(
                            subscription_id,
                            revision.revision_id,
                            current,
                        ),
                        schedule_revision_id=revision.revision_id,
                        due_date=current,
                    )
                )
            current = advance_occurrence(
                revision.frequency,
                current,
                anchor_date=revision.subscription_date,
            )
    return tuple(sorted(occurrences, key=lambda item: item.due_date))


def project_schedule(
    *,
    subscription_id: str,
    revisions: Sequence[SubscriptionScheduleRevision],
    posted_due_dates: set[date],
    as_of: date,
    pauses: Sequence[SubscriptionPauseInterval] = (),
) -> SubscriptionScheduleProjection:
    ordered = _validated_revisions(revisions)
    start = ordered[0].effective_from
    through_today = project_occurrences(
        subscription_id=subscription_id,
        revisions=ordered,
        start=start,
        end=as_of,
        pauses=pauses,
    )
    outstanding = tuple(
        occurrence
        for occurrence in through_today
        if occurrence.due_date not in posted_due_dates and not _is_paused(as_of, pauses)
    )
    if outstanding:
        return SubscriptionScheduleProjection(
            as_of=as_of,
            next_due=outstanding[0],
            outstanding=outstanding,
        )

    cursor = as_of + timedelta(days=1)
    horizon = date(as_of.year + 8, 12, 31)
    future = project_occurrences(
        subscription_id=subscription_id,
        revisions=ordered,
        start=cursor,
        end=horizon,
        pauses=pauses,
    )
    for occurrence in future:
        if occurrence.due_date not in posted_due_dates:
            return SubscriptionScheduleProjection(
                as_of=as_of,
                next_due=occurrence,
                outstanding=(),
            )
    return SubscriptionScheduleProjection(as_of=as_of, next_due=None, outstanding=())


def next_occurrence_on_or_after(
    frequency: ScheduleFrequency,
    start: date,
    *,
    anchor_date: date,
) -> date:
    start = max(start, anchor_date)
    if frequency == "weekly":
        weeks = (start - anchor_date).days // 7
        candidate = anchor_date + timedelta(weeks=weeks)
        return candidate if candidate >= start else candidate + timedelta(weeks=1)
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}[frequency]
    elapsed = (start.year - anchor_date.year) * 12 + start.month - anchor_date.month
    offset = (elapsed // months) * months
    month_index = anchor_date.year * 12 + anchor_date.month - 1 + offset
    year, zero_month = divmod(month_index, 12)
    candidate = _calendar_date(anchor_date, year, zero_month + 1)
    if candidate >= start:
        return candidate
    year, zero_month = divmod(month_index + months, 12)
    return _calendar_date(anchor_date, year, zero_month + 1)


def advance_occurrence(
    frequency: ScheduleFrequency,
    current: date,
    *,
    anchor_date: date,
) -> date:
    return next_occurrence_on_or_after(
        frequency, current + timedelta(days=1), anchor_date=anchor_date
    )


def _calendar_date(anchor_date: date, year: int, month: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    day = min(anchor_date.day, last_day)
    return date(year, month, day)


def _validated_revisions(
    revisions: Sequence[SubscriptionScheduleRevision],
) -> tuple[SubscriptionScheduleRevision, ...]:
    if not revisions:
        raise ValueError("subscription requires at least one schedule revision")
    # Empty windows retain old posted identities but generate no new charges.
    ordered = tuple(
        sorted(
            (item for item in revisions if item.effective_until != item.effective_from),
            key=lambda item: item.effective_from,
        )
    )
    open_revisions = 0
    for index, revision in enumerate(ordered):
        if revision.effective_until is None:
            open_revisions += 1
            if index != len(ordered) - 1:
                raise ValueError("only the latest schedule revision may be open")
        elif revision.effective_until < revision.effective_from:
            raise ValueError("schedule revision effective window is reversed")
        if index > 0 and ordered[index - 1].effective_until != revision.effective_from:
            raise ValueError("schedule revisions must form one continuous timeline")
    if open_revisions != 1:
        raise ValueError("subscription requires exactly one open schedule revision")
    return ordered


def _is_paused(
    occurrence_date: date,
    pauses: Sequence[SubscriptionPauseInterval],
) -> bool:
    return any(
        interval.paused_from <= occurrence_date
        and (interval.resumed_on is None or occurrence_date < interval.resumed_on)
        for interval in pauses
    )
