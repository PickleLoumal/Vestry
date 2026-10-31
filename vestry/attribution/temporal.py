"""Calendar-date operations using Arrow's vector kernels.

These are calendar buckets, not fiscal calendarization, accrued costs or
cash-flow forecasts. Timestamp instants use the derivation's declared timezone;
date and timezone-free values retain their calendar. Weeks begin on Monday.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.compute as pc


def date_buckets(values: list[date | None], unit: str) -> list[date | None]:
    return pc.floor_temporal(
        pa.array(values, type=pa.date32()), unit=unit, week_starts_monday=True
    ).to_pylist()


def verify_date_bucket(formula, output, source):
    if source.literal is None or source.literal.datatype not in {
        "date",
        "datetime",
        "null",
    }:
        raise ValueError(
            "date_bucket requires a canonical date, timestamp or null input"
        )
    if output.literal is None or output.literal.datatype not in {"date", "null"}:
        raise ValueError(
            "date_bucket requires a canonical date or explicit null output"
        )
    raw = (
        date.fromisoformat(source.literal.lexical_value)
        if source.literal.datatype == "date"
        else None
    )
    if source.literal.datatype == "datetime":
        instant = datetime.fromisoformat(source.literal.lexical_value)
        raw = (
            instant.astimezone(ZoneInfo(formula.timezone))
            if instant.tzinfo is not None
            else instant
        ).date()
    expected = date_buckets([raw], formula.unit)[0]
    return (
        output.literal.datatype == "null"
        if expected is None
        else output.literal.datatype == "date"
        and output.literal.lexical_value == expected.isoformat()
    )
