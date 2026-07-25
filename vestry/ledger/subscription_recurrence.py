"""
Recurrence helpers for subscription billing anchors.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from datetime import date, datetime, timedelta


def due_unposted_occurrences(
    *,
    subscription_id: str,
    billing_anchor_date: date,
    frequency: str,
    created_at: datetime | date,
    existing_external_refs: Iterable[str],
    as_of: date,
) -> list[date]:
    """Return due occurrences through as_of that have not already been posted."""
    posted_refs = set(existing_external_refs)
    return [
        occurrence
        for occurrence in occurrences_through(
            billing_anchor_date=billing_anchor_date,
            frequency=frequency,
            created_at=created_at,
            as_of=as_of,
        )
        if _external_ref(subscription_id, occurrence) not in posted_refs
    ]


def compute_next_due_date(
    *,
    subscription_id: str,
    billing_anchor_date: date,
    frequency: str,
    created_at: datetime | date,
    existing_external_refs: Iterable[str],
    as_of: date,
) -> date:
    due = due_unposted_occurrences(
        subscription_id=subscription_id,
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        created_at=created_at,
        existing_external_refs=existing_external_refs,
        as_of=as_of,
    )
    if due:
        return due[0]

    candidate = next_occurrence_on_or_after(
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        start=as_of + timedelta(days=1),
    )
    posted_refs = set(existing_external_refs)
    while _external_ref(subscription_id, candidate) in posted_refs:
        candidate = _advance(candidate, billing_anchor_date, frequency)
    return candidate


def occurrences_through(
    *,
    billing_anchor_date: date,
    frequency: str,
    created_at: datetime | date,
    as_of: date,
) -> list[date]:
    start = effective_schedule_start_date(
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        created_at=created_at,
    )
    first = next_occurrence_on_or_after(
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        start=start,
    )
    occurrences: list[date] = []
    current = first
    while current <= as_of:
        occurrences.append(current)
        current = _advance(current, billing_anchor_date, frequency)
    return occurrences


def occurrences_between(
    *,
    billing_anchor_date: date,
    frequency: str,
    start: date,
    end: date,
) -> list[date]:
    """Return canonical schedule slots inside an inclusive date window."""

    if end < start:
        return []
    current = next_occurrence_on_or_after(
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        start=start,
    )
    occurrences: list[date] = []
    while current <= end:
        occurrences.append(current)
        current = _advance(current, billing_anchor_date, frequency)
    return occurrences


def paid_occurrence_slots(
    *,
    paid_dates: Iterable[date],
    billing_anchor_date: date,
    frequency: str,
    schedule_start: date,
    schedule_end: date,
) -> set[date]:
    """Map recorded payment dates onto canonical recurrence slots."""

    recorded = set(paid_dates)
    if not recorded:
        return set()
    schedule = occurrences_between(
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        start=schedule_start,
        end=max(schedule_end, max(recorded)),
    )
    if not schedule:
        return set()
    tolerance_days = 3 if _normalize_frequency(frequency) == "weekly" else 7
    matched: set[date] = set()
    for paid_date in recorded:
        slot = min(schedule, key=lambda item: (abs((item - paid_date).days), item))
        if abs((slot - paid_date).days) <= tolerance_days:
            matched.add(slot)
    return matched


def effective_schedule_start_date(
    *,
    billing_anchor_date: date,
    frequency: str,
    created_at: datetime | date,
) -> date:
    """Return the first date that can generate subscription occurrences."""
    created_date = _created_date(created_at)
    if billing_anchor_date >= created_date:
        return created_date

    # A freshly recorded subscription may use the most recent billing date as
    # its anchor. Older anchors remain phase markers and must not backfill.
    previous_occurrence = previous_occurrence_on_or_before(
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        end=created_date,
    )
    if previous_occurrence == billing_anchor_date:
        return billing_anchor_date
    return created_date


def next_occurrence_on_or_after(
    *,
    billing_anchor_date: date,
    frequency: str,
    start: date,
) -> date:
    normalized = _normalize_frequency(frequency)
    if normalized == "weekly":
        days_until_anchor = (billing_anchor_date.weekday() - start.weekday()) % 7
        return start + timedelta(days=days_until_anchor)

    if normalized == "yearly":
        candidate = _clamped_date(
            start.year,
            billing_anchor_date.month,
            billing_anchor_date.day,
        )
        if candidate < start:
            candidate = _clamped_date(
                start.year + 1,
                billing_anchor_date.month,
                billing_anchor_date.day,
            )
        return candidate

    month_step = 3 if normalized == "quarterly" else 1
    for month_offset in range(0, month_step + 12):
        month_index = start.month - 1 + month_offset
        year = start.year + month_index // 12
        month = month_index % 12 + 1
        if normalized == "quarterly" and (month - billing_anchor_date.month) % 3 != 0:
            continue
        candidate = _clamped_date(year, month, billing_anchor_date.day)
        if candidate >= start:
            return candidate

    raise RuntimeError("Unable to compute next subscription occurrence")


def previous_occurrence_on_or_before(
    *,
    billing_anchor_date: date,
    frequency: str,
    end: date,
) -> date:
    normalized = _normalize_frequency(frequency)
    if normalized == "weekly":
        days_since_anchor = (end.weekday() - billing_anchor_date.weekday()) % 7
        return end - timedelta(days=days_since_anchor)

    candidate = next_occurrence_on_or_after(
        billing_anchor_date=billing_anchor_date,
        frequency=frequency,
        start=end,
    )
    if candidate == end:
        return candidate
    return _retreat(candidate, billing_anchor_date, frequency)


def _advance(current: date, billing_anchor_date: date, frequency: str) -> date:
    normalized = _normalize_frequency(frequency)
    if normalized == "weekly":
        return current + timedelta(days=7)
    if normalized == "quarterly":
        return _add_months(current, 3, billing_anchor_date.day)
    if normalized == "yearly":
        return _add_months(current, 12, billing_anchor_date.day)
    return _add_months(current, 1, billing_anchor_date.day)


def _retreat(current: date, billing_anchor_date: date, frequency: str) -> date:
    normalized = _normalize_frequency(frequency)
    if normalized == "weekly":
        return current - timedelta(days=7)
    if normalized == "quarterly":
        return _add_months(current, -3, billing_anchor_date.day)
    if normalized == "yearly":
        return _add_months(current, -12, billing_anchor_date.day)
    return _add_months(current, -1, billing_anchor_date.day)


def _add_months(current: date, months: int, anchor_day: int) -> date:
    month_index = current.month - 1 + months
    year = current.year + month_index // 12
    month = month_index % 12 + 1
    return _clamped_date(year, month, anchor_day)


def _clamped_date(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _created_date(value: datetime | date) -> date:
    if isinstance(value, datetime):
        return value.date()
    return value


def _external_ref(subscription_id: str, occurrence: date) -> str:
    return f"subscription:{subscription_id}:{occurrence.isoformat()}"


def _normalize_frequency(frequency: str) -> str:
    normalized = (frequency or "monthly").lower().strip()
    if normalized in {"weekly", "monthly", "quarterly", "yearly"}:
        return normalized
    return "monthly"
