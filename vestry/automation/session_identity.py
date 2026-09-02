"""Stable chat-session identity for durable Automation attempts."""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from vestry.ledger.business_date import DEFAULT_LEDGER_TIMEZONE

_AUTOMATION_ATTEMPT_SESSION_PATTERN = re.compile(
    r"^automation:(?P<automation_id>[^:]+):run:(?P<run_id>[^:]+):"
    r"attempt:(?P<attempt_no>[1-9][0-9]*)$"
)

AUTOMATION_ATTEMPT_RUN_ID_PREFIX = "automation-attempt:"


def automation_attempt_run_id(attempt_id: UUID) -> str:
    """Return the chat run id reserved for one run attempt."""
    return f"{AUTOMATION_ATTEMPT_RUN_ID_PREFIX}{attempt_id}"


def is_automation_attempt_run_id(run_id: str) -> bool:
    """True when a chat run id belongs to a durable Automation attempt."""
    return run_id.startswith(AUTOMATION_ATTEMPT_RUN_ID_PREFIX)


def automation_attempt_session_id(
    *,
    automation_id: UUID,
    run_id: UUID,
    attempt_no: int,
) -> str:
    """Return the session id reserved for one run attempt."""
    return f"automation:{automation_id}:run:{run_id}:attempt:{attempt_no}"


def canonical_automation_attempt_session_id(value: str) -> str | None:
    """Canonicalize one durable Automation-attempt chat session id."""
    match = _AUTOMATION_ATTEMPT_SESSION_PATTERN.fullmatch(value)
    if match is None:
        return None
    try:
        automation_id = UUID(match.group("automation_id"))
        run_id = UUID(match.group("run_id"))
    except ValueError:
        return None
    return automation_attempt_session_id(
        automation_id=automation_id,
        run_id=run_id,
        attempt_no=int(match.group("attempt_no")),
    )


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
