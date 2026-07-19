"""Stable chat-session identity for durable Automation attempts."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from vestry.ledger.business_date import DEFAULT_LEDGER_TIMEZONE


def automation_attempt_session_id(
    *,
    automation_id: UUID,
    run_id: UUID,
    attempt_no: int,
) -> str:
    """Return the session id reserved for one run attempt."""
    return f"automation:{automation_id}:run:{run_id}:attempt:{attempt_no}"


def automation_attempt_title(
    *,
    automation_name: str,
    started_at: datetime,
    attempt_no: int,
    timezone: str | None = None,
) -> str:
    """Return the stable history title shown before and during an attempt."""
    name = automation_name.strip() or "Automation"
    tz_name = (timezone or "").strip() or DEFAULT_LEDGER_TIMEZONE
    try:
        zone = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo(DEFAULT_LEDGER_TIMEZONE)
        tz_name = DEFAULT_LEDGER_TIMEZONE
    local = started_at.astimezone(zone)
    abbrev = local.tzname() or tz_name.rsplit("/", 1)[-1]
    return f"{name} · {local:%Y-%m-%d %H:%M} {abbrev} · Attempt {attempt_no}"
