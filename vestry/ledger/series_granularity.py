"""Shared date-bucket semantics for financial trend series."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from typing import Literal

SeriesGranularity = Literal["day", "month"]
DAILY_SERIES_MAX_DAYS = 45


def resolve_series_granularity(start_date: date, end_date: date) -> SeriesGranularity:
    """Use daily points for compact ranges and calendar-month buckets otherwise."""

    return (
        "day"
        if (end_date - start_date).days + 1 <= DAILY_SERIES_MAX_DAYS
        else "month"
    )


def financial_flow_ranges(
    start_date: date,
    end_date: date,
    granularity: SeriesGranularity | None = None,
) -> tuple[tuple[date, date], ...]:
    """Return exact inclusive buckets shared by financial and transaction summaries."""

    resolved = granularity or resolve_series_granularity(start_date, end_date)
    if resolved == "day":
        return tuple(
            (start_date + timedelta(days=offset), start_date + timedelta(days=offset))
            for offset in range((end_date - start_date).days + 1)
        )

    buckets: list[tuple[date, date]] = []
    cursor = start_date
    while cursor <= end_date:
        bucket_end = min(
            date(cursor.year, cursor.month, monthrange(cursor.year, cursor.month)[1]),
            end_date,
        )
        buckets.append((cursor, bucket_end))
        cursor = bucket_end + timedelta(days=1)
    return tuple(buckets)
