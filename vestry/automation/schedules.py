"""Validation and next-occurrence calculation for Automation schedules."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class InvalidScheduleError(ValueError):
    """Raised when an Automation schedule cannot be evaluated safely."""


_ParsedCron = tuple[
    set[int],
    set[int],
    set[int],
    set[int],
    set[int],
    bool,
    bool,
]


def _timezone(name: object) -> ZoneInfo:
    if not isinstance(name, str) or not name.strip():
        raise InvalidScheduleError("timezone must be a valid IANA timezone")
    try:
        return ZoneInfo(name.strip())
    except ZoneInfoNotFoundError as exc:
        raise InvalidScheduleError(f"unknown IANA timezone: {name}") from exc


def _parse_field(value: str, *, minimum: int, maximum: int) -> tuple[set[int], bool]:
    if not value:
        raise InvalidScheduleError("cron fields cannot be empty")
    wildcard = value == "*"
    selected: set[int] = set()
    for part in value.split(","):
        if not part:
            raise InvalidScheduleError(f"invalid cron field: {value}")
        base, separator, step_text = part.partition("/")
        step = 1
        if separator:
            try:
                step = int(step_text)
            except ValueError as exc:
                raise InvalidScheduleError(f"invalid cron step: {part}") from exc
            if step <= 0:
                raise InvalidScheduleError(f"invalid cron step: {part}")

        if base == "*":
            start, end = minimum, maximum
        elif "-" in base:
            start_text, end_text = base.split("-", 1)
            try:
                start, end = int(start_text), int(end_text)
            except ValueError as exc:
                raise InvalidScheduleError(f"invalid cron range: {part}") from exc
        else:
            try:
                start = end = int(base)
            except ValueError as exc:
                raise InvalidScheduleError(f"invalid cron value: {part}") from exc

        if start < minimum or end > maximum or start > end:
            raise InvalidScheduleError(f"cron value out of range: {part}")
        selected.update(range(start, end + 1, step))
    return selected, wildcard


def _parse_cron(expression: object) -> _ParsedCron:
    if not isinstance(expression, str):
        raise InvalidScheduleError("cron expression must be a string")
    fields = expression.split()
    if len(fields) != 5:
        raise InvalidScheduleError("cron expression must contain exactly five fields")
    minutes, _ = _parse_field(fields[0], minimum=0, maximum=59)
    hours, _ = _parse_field(fields[1], minimum=0, maximum=23)
    days, days_wildcard = _parse_field(fields[2], minimum=1, maximum=31)
    months, _ = _parse_field(fields[3], minimum=1, maximum=12)
    weekdays, weekdays_wildcard = _parse_field(fields[4], minimum=0, maximum=7)
    if 7 in weekdays:
        weekdays.discard(7)
        weekdays.add(0)
    return (
        minutes,
        hours,
        days,
        months,
        weekdays,
        days_wildcard,
        weekdays_wildcard,
    )


def _cron_matches(
    local: datetime,
    parsed: _ParsedCron,
) -> bool:
    minutes, hours, days, months, weekdays, days_wildcard, weekdays_wildcard = parsed
    if (
        local.minute not in minutes
        or local.hour not in hours
        or local.month not in months
    ):
        return False
    day_matches = local.day in days
    # Python Monday=0; cron Sunday=0.
    weekday_matches = ((local.weekday() + 1) % 7) in weekdays
    if days_wildcard:
        return weekday_matches
    if weekdays_wildcard:
        return day_matches
    # Vixie cron semantics: day-of-month and day-of-week are ORed when both
    # fields are restricted.
    return day_matches or weekday_matches


def _coerce_after(after: datetime) -> datetime:
    if after.tzinfo is None or after.utcoffset() is None:
        raise InvalidScheduleError("after must be timezone-aware")
    return after.astimezone(timezone.utc)


def _interval_every(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 12:
        raise InvalidScheduleError("interval every must be between 1 and 12")
    return value


def _interval_unit(value: object) -> str:
    if value not in {"day", "week", "month"}:
        raise InvalidScheduleError("interval unit must be 'day', 'week', or 'month'")
    return str(value)


def _interval_anchor_date(value: object) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise InvalidScheduleError("interval anchor_date must be an ISO date")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise InvalidScheduleError("interval anchor_date must be an ISO date") from exc


def _interval_local_time(value: object) -> tuple[int, int]:
    if not isinstance(value, str):
        raise InvalidScheduleError("interval local_time must use HH:MM")
    fields = value.split(":")
    if len(fields) != 2 or not all(field.isdigit() for field in fields):
        raise InvalidScheduleError("interval local_time must use HH:MM")
    hour, minute = (int(field) for field in fields)
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise InvalidScheduleError("interval local_time must use HH:MM")
    return hour, minute


def _interval_days_of_week(value: object, *, unit: str) -> frozenset[int] | None:
    if value is None:
        return None
    if unit != "week":
        raise InvalidScheduleError(
            "interval days_of_week is only valid for week intervals"
        )
    if not isinstance(value, (list, tuple)) or not value:
        raise InvalidScheduleError(
            "interval days_of_week must contain between 1 and 7 weekdays"
        )
    if len(value) > 7:
        raise InvalidScheduleError(
            "interval days_of_week must contain between 1 and 7 weekdays"
        )
    weekdays: set[int] = set()
    for weekday in value:
        if (
            isinstance(weekday, bool)
            or not isinstance(weekday, int)
            or not 0 <= weekday <= 6
        ):
            raise InvalidScheduleError(
                "interval days_of_week values must be between 0 and 6"
            )
        weekdays.add(weekday)
    if len(weekdays) != len(value):
        raise InvalidScheduleError("interval days_of_week values must be unique")
    return frozenset(weekdays)


def _cron_weekday(value: date) -> int:
    """Return cron weekday numbering (Sunday=0, Monday=1)."""
    return (value.weekday() + 1) % 7


def _first_selected_weekday(anchor: date, weekdays: frozenset[int]) -> date:
    for offset in range(7):
        candidate = anchor + timedelta(days=offset)
        if _cron_weekday(candidate) in weekdays:
            return candidate
    raise InvalidScheduleError("interval days_of_week must contain a weekday")


def _matches_interval_date(
    candidate: date,
    *,
    anchor: date,
    every: int,
    unit: str,
    days_of_week: frozenset[int] | None = None,
) -> bool:
    elapsed_days = (candidate - anchor).days
    if elapsed_days < 0:
        return False
    if unit == "day":
        return elapsed_days % every == 0
    if unit == "week":
        if days_of_week is not None:
            first_selected = _first_selected_weekday(anchor, days_of_week)
            if (
                candidate < first_selected
                or _cron_weekday(candidate) not in days_of_week
            ):
                return False
            first_week_start = first_selected - timedelta(
                days=first_selected.weekday()
            )
            candidate_week_start = candidate - timedelta(days=candidate.weekday())
            elapsed_weeks = (candidate_week_start - first_week_start).days // 7
            return elapsed_weeks >= 0 and elapsed_weeks % every == 0
        return elapsed_days % (every * 7) == 0

    elapsed_months = (
        (candidate.year - anchor.year) * 12 + candidate.month - anchor.month
    )
    if elapsed_months < 0 or elapsed_months % every != 0:
        return False
    anchored_day = min(anchor.day, monthrange(candidate.year, candidate.month)[1])
    return candidate.day == anchored_day


def _compute_next_interval_run(
    schedule: Mapping[str, Any],
    *,
    after_utc: datetime,
    tz: ZoneInfo,
) -> datetime:
    every = _interval_every(schedule.get("every"))
    unit = _interval_unit(schedule.get("unit"))
    anchor_date = _interval_anchor_date(schedule.get("anchor_date"))
    days_of_week = _interval_days_of_week(
        schedule.get("days_of_week"),
        unit=unit,
    )
    hour, minute = _interval_local_time(schedule.get("local_time"))
    first_search_day = max(anchor_date, after_utc.astimezone(tz).date())
    search_days = every * {"day": 1, "week": 7, "month": 31}[unit] + 366

    for day_offset in range(search_days + 1):
        local_day = first_search_day + timedelta(days=day_offset)
        if not _matches_interval_date(
            local_day,
            anchor=anchor_date,
            every=every,
            unit=unit,
            days_of_week=days_of_week,
        ):
            continue

        wall_time = datetime.combine(local_day, datetime.min.time()).replace(
            hour=hour,
            minute=minute,
        )
        local = wall_time.replace(tzinfo=tz, fold=0)
        candidate = local.astimezone(timezone.utc)
        if candidate <= after_utc:
            continue
        round_trip = candidate.astimezone(tz)
        if round_trip.replace(tzinfo=None) != wall_time:
            continue
        return candidate
    raise InvalidScheduleError(
        "interval schedule has no occurrence in the supported search window"
    )


def compute_next_run_at(
    schedule: Mapping[str, Any],
    *,
    after: datetime,
) -> datetime | None:
    """Return the first schedule occurrence strictly after ``after`` in UTC."""
    after_utc = _coerce_after(after)
    kind = schedule.get("kind")
    tz = _timezone(schedule.get("timezone"))

    if kind == "once":
        raw = schedule.get("run_at")
        if isinstance(raw, str):
            try:
                run_at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError as exc:
                raise InvalidScheduleError("run_at must be an ISO datetime") from exc
        elif isinstance(raw, datetime):
            run_at = raw
        else:
            raise InvalidScheduleError("run_at must be an ISO datetime")
        if run_at.tzinfo is None or run_at.utcoffset() is None:
            wall_time = run_at
            run_at = wall_time.replace(tzinfo=tz, fold=0)
            round_trip = run_at.astimezone(timezone.utc).astimezone(tz)
            if round_trip.replace(tzinfo=None) != wall_time:
                raise InvalidScheduleError(
                    "run_at is not a valid local time in the requested timezone"
                )
        run_at_utc = run_at.astimezone(timezone.utc)
        return run_at_utc if run_at_utc > after_utc else None

    if kind == "interval":
        return _compute_next_interval_run(schedule, after_utc=after_utc, tz=tz)

    if kind != "cron":
        raise InvalidScheduleError(
            "schedule kind must be 'once', 'interval', or 'cron'"
        )

    parsed = _parse_cron(schedule.get("expression"))
    minutes, hours, *_ = parsed
    first_local_day = after_utc.astimezone(tz).date()
    # Iterate calendar days and only the selected hour/minute combinations.
    # This keeps sparse yearly cron expressions cheap while still using an UTC
    # round trip to reject non-existent DST wall-clock minutes.
    for day_offset in range(366 * 5 + 1):
        local_day = first_local_day + timedelta(days=day_offset)
        for hour in sorted(hours):
            for minute in sorted(minutes):
                wall_time = datetime.combine(
                    local_day,
                    datetime.min.time(),
                ).replace(hour=hour, minute=minute)
                local = wall_time.replace(tzinfo=tz, fold=0)
                candidate = local.astimezone(timezone.utc)
                if candidate <= after_utc:
                    continue
                round_trip = candidate.astimezone(tz)
                if round_trip.replace(tzinfo=None) != wall_time:
                    continue
                if _cron_matches(local, parsed):
                    return candidate
    raise InvalidScheduleError("cron schedule has no occurrence within five years")


def validate_schedule(schedule: Mapping[str, Any], *, now: datetime) -> datetime | None:
    """Validate a schedule and return its next UTC occurrence."""
    return compute_next_run_at(schedule, after=now)
