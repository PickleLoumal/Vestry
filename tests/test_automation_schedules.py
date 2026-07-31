from __future__ import annotations

from datetime import datetime, timezone

import pytest

from vestry.automation.schedules import InvalidScheduleError, compute_next_run_at


def test_daily_cron_uses_the_requested_iana_timezone() -> None:
    next_run = compute_next_run_at(
        {
            "kind": "cron",
            "expression": "0 3 * * *",
            "timezone": "Asia/Hong_Kong",
        },
        after=datetime(2026, 7, 9, 20, 0, tzinfo=timezone.utc),
    )

    assert next_run == datetime(2026, 7, 10, 19, 0, tzinfo=timezone.utc)


def test_once_schedule_interprets_naive_run_at_in_named_timezone() -> None:
    next_run = compute_next_run_at(
        {
            "kind": "once",
            "run_at": "2026-07-10T09:30:00",
            "timezone": "Asia/Hong_Kong",
        },
        after=datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
    )

    assert next_run == datetime(2026, 7, 10, 1, 30, tzinfo=timezone.utc)


def test_cron_runs_only_once_when_dst_repeats_a_local_minute() -> None:
    schedule = {
        "kind": "cron",
        "expression": "30 1 * * *",
        "timezone": "America/New_York",
    }

    first = compute_next_run_at(
        schedule,
        after=datetime(2026, 11, 1, 4, 0, tzinfo=timezone.utc),
    )
    second = compute_next_run_at(schedule, after=first)

    assert first == datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)
    assert second == datetime(2026, 11, 2, 6, 30, tzinfo=timezone.utc)


def test_cron_skips_a_local_minute_that_does_not_exist_during_dst() -> None:
    next_run = compute_next_run_at(
        {
            "kind": "cron",
            "expression": "30 2 * * *",
            "timezone": "America/New_York",
        },
        after=datetime(2026, 3, 8, 5, 0, tzinfo=timezone.utc),
    )

    assert next_run == datetime(2026, 3, 9, 6, 30, tzinfo=timezone.utc)


def test_week_interval_runs_on_selected_day_of_week() -> None:
    schedule = {
        "kind": "interval",
        "every": 1,
        "unit": "week",
        "days_of_week": [6],
        "local_time": "09:00",
        "anchor_date": "2026-07-31",
        "timezone": "Asia/Hong_Kong",
    }

    next_run = compute_next_run_at(
        schedule,
        after=datetime(2026, 7, 31, 0, 0, tzinfo=timezone.utc),
    )

    assert next_run == datetime(2026, 8, 1, 1, 0, tzinfo=timezone.utc)


def test_multi_week_interval_keeps_selected_weekday_cadence() -> None:
    schedule = {
        "kind": "interval",
        "every": 2,
        "unit": "week",
        "days_of_week": [6],
        "local_time": "09:00",
        "anchor_date": "2026-07-31",
        "timezone": "Asia/Hong_Kong",
    }

    first = compute_next_run_at(
        schedule,
        after=datetime(2026, 7, 31, 0, 0, tzinfo=timezone.utc),
    )
    second = compute_next_run_at(schedule, after=first)

    assert first == datetime(2026, 8, 1, 1, 0, tzinfo=timezone.utc)
    assert second == datetime(2026, 8, 15, 1, 0, tzinfo=timezone.utc)


def test_days_of_week_are_only_valid_for_week_intervals() -> None:
    with pytest.raises(
        InvalidScheduleError,
        match="days_of_week is only valid for week intervals",
    ):
        compute_next_run_at(
            {
                "kind": "interval",
                "every": 1,
                "unit": "day",
                "days_of_week": [6],
                "local_time": "09:00",
                "anchor_date": "2026-07-31",
                "timezone": "Asia/Hong_Kong",
            },
            after=datetime(2026, 7, 31, 0, 0, tzinfo=timezone.utc),
        )
