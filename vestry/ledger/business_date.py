"""Calendar-date policy for ledger activity."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

LEDGER_BUSINESS_TIMEZONE = ZoneInfo("Asia/Hong_Kong")


def ledger_business_date(now: datetime | None = None) -> date:
    """Return the current ledger date in Vestry's business timezone.

    ``now`` is injectable so date-sensitive writes are deterministic in tests
    and do not depend on the host machine's local timezone.
    """
    effective_now = now or datetime.now(timezone.utc)
    if effective_now.tzinfo is None or effective_now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return effective_now.astimezone(LEDGER_BUSINESS_TIMEZONE).date()
