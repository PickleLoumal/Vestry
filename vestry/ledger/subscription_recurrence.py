"""Canonical recurrence and occurrence identity for subscriptions."""

from __future__ import annotations

import calendar
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

ScheduleFrequency = Literal["weekly", "monthly", "quarterly", "yearly"]
DayMode = Literal["day_of_month", "end_of_month"]


@dataclass(frozen=True, slots=True)
class SubscriptionScheduleRule:
    frequency: ScheduleFrequency
    weekday: int | None = None
    day_mode: DayMode | None = None
    day_of_month: int | None = None
    month_of_year: int | None = None
    quarter_phase_month: int | None = None

    def __post_init__(self) -> None:
        if self.frequency == "weekly":
            if self.weekday is None or not 0 <= self.weekday <= 6:
                raise ValueError("weekly schedule requires weekday from 0 to 6")
            if any(
                value is not None
                for value in (
                    self.day_mode,
                    self.day_of_month,
                    self.month_of_year,
                    self.quarter_phase_month,
                )
            ):
                raise ValueError("weekly schedule cannot contain month/day fields")
            return

        if self.day_mode not in {"day_of_month", "end_of_month"}:
            raise ValueError("calendar schedule requires a day_mode")
        if self.day_mode == "day_of_month":
            if self.day_of_month is None or not 1 <= self.day_of_month <= 31:
                raise ValueError("day_of_month schedule requires a day from 1 to 31")
        elif self.day_of_month is not None:
            raise ValueError("end_of_month schedule cannot contain day_of_month")

        if self.frequency == "monthly":
            if self.month_of_year is not None or self.quarter_phase_month is not None:
                raise ValueError("monthly schedule cannot contain a month phase")
        elif self.frequency == "quarterly":
            if (
                self.quarter_phase_month is None
                or not 1 <= self.quarter_phase_month <= 3
            ):
                raise ValueError("quarterly schedule requires phase month from 1 to 3")
            if self.month_of_year is not None:
                raise ValueError("quarterly schedule cannot contain month_of_year")
        elif self.frequency == "yearly":
            if self.month_of_year is None or not 1 <= self.month_of_year <= 12:
                raise ValueError("yearly schedule requires month_of_year from 1 to 12")
            if self.quarter_phase_month is not None:
                raise ValueError("yearly schedule cannot contain quarter_phase_month")

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> SubscriptionScheduleRule:
        frequency = str(value.get("frequency") or "").strip().lower()
        if frequency not in {"weekly", "monthly", "quarterly", "yearly"}:
            raise ValueError("frequency must be weekly, monthly, quarterly, or yearly")
        return cls(
            frequency=frequency,  # type: ignore[arg-type]
            weekday=_optional_int(value.get("weekday")),
            day_mode=_optional_str(value.get("day_mode")),  # type: ignore[arg-type]
            day_of_month=_optional_int(value.get("day_of_month")),
            month_of_year=_optional_int(value.get("month_of_year")),
            quarter_phase_month=_optional_int(value.get("quarter_phase_month")),
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"frequency": self.frequency}
        if self.weekday is not None:
            payload["weekday"] = self.weekday
        if self.day_mode is not None:
            payload["day_mode"] = self.day_mode
        if self.day_of_month is not None:
            payload["day_of_month"] = self.day_of_month
        if self.month_of_year is not None:
            payload["month_of_year"] = self.month_of_year
        if self.quarter_phase_month is not None:
            payload["quarter_phase_month"] = self.quarter_phase_month
        return payload


@dataclass(frozen=True, slots=True)
class SubscriptionScheduleRevision:
    revision_id: str
    effective_from: date
    effective_until: date | None
    timezone: str
    rule: SubscriptionScheduleRule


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


def project_occurrences(
    *,
    subscription_id: str,
    revisions: Sequence[SubscriptionScheduleRevision],
    start: date,
    end: date,
    pauses: Sequence[SubscriptionPauseInterval] = (),
) -> tuple[SubscriptionOccurrence, ...]:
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
        current = next_occurrence_on_or_after(revision.rule, revision_start)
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
            current = advance_occurrence(revision.rule, current)
    return tuple(sorted(occurrences, key=lambda item: item.due_date))


def project_schedule(
    *,
    subscription_id: str,
    revisions: Sequence[SubscriptionScheduleRevision],
    posted_occurrence_keys: set[str],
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
        if occurrence.occurrence_key not in posted_occurrence_keys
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
        if occurrence.occurrence_key not in posted_occurrence_keys:
            return SubscriptionScheduleProjection(
                as_of=as_of,
                next_due=occurrence,
                outstanding=(),
            )
    return SubscriptionScheduleProjection(as_of=as_of, next_due=None, outstanding=())


def next_occurrence_on_or_after(
    rule: SubscriptionScheduleRule,
    start: date,
) -> date:
    if rule.frequency == "weekly":
        assert rule.weekday is not None
        return start + timedelta(days=(rule.weekday - start.weekday()) % 7)

    if rule.frequency == "yearly":
        assert rule.month_of_year is not None
        candidate = _calendar_date(rule, start.year, rule.month_of_year)
        return (
            candidate
            if candidate >= start
            else _calendar_date(rule, start.year + 1, rule.month_of_year)
        )

    step = 3 if rule.frequency == "quarterly" else 1
    for offset in range(15):
        month_index = start.year * 12 + start.month - 1 + offset
        year, zero_month = divmod(month_index, 12)
        month = zero_month + 1
        if rule.frequency == "quarterly":
            assert rule.quarter_phase_month is not None
            if (month - rule.quarter_phase_month) % step != 0:
                continue
        candidate = _calendar_date(rule, year, month)
        if candidate >= start:
            return candidate
    raise RuntimeError("unable to compute subscription occurrence")


def advance_occurrence(
    rule: SubscriptionScheduleRule,
    current: date,
) -> date:
    if rule.frequency == "weekly":
        return current + timedelta(days=7)
    months = (
        1 if rule.frequency == "monthly" else 3 if rule.frequency == "quarterly" else 12
    )
    month_index = current.year * 12 + current.month - 1 + months
    year, zero_month = divmod(month_index, 12)
    return _calendar_date(rule, year, zero_month + 1)


def _calendar_date(rule: SubscriptionScheduleRule, year: int, month: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    day = (
        last_day
        if rule.day_mode == "end_of_month"
        else min(int(rule.day_of_month or 1), last_day)
    )
    return date(year, month, day)


def _validated_revisions(
    revisions: Sequence[SubscriptionScheduleRevision],
) -> tuple[SubscriptionScheduleRevision, ...]:
    if not revisions:
        raise ValueError("subscription requires at least one schedule revision")
    ordered = tuple(sorted(revisions, key=lambda item: item.effective_from))
    open_revisions = 0
    for index, revision in enumerate(ordered):
        if revision.effective_until is None:
            open_revisions += 1
            if index != len(ordered) - 1:
                raise ValueError("only the latest schedule revision may be open")
        elif revision.effective_until <= revision.effective_from:
            raise ValueError("schedule revision effective window is empty")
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


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None
