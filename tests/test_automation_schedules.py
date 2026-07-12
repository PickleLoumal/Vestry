from __future__ import annotations

from datetime import datetime, timezone

from vestry.automation.schedules import compute_next_run_at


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
