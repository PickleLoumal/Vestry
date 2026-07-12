"""Stable chat-session identity for durable Automation attempts."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo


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
) -> str:
    """Return the stable history title shown before and during an attempt."""
    name = automation_name.strip() or "Automation"
    local = started_at.astimezone(ZoneInfo("Asia/Hong_Kong"))
    return f"{name} · {local:%Y-%m-%d %H:%M} HKT · Attempt {attempt_no}"
