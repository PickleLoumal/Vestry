"""Calendar-date policy for ledger activity."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_LEDGER_TIMEZONE = "Asia/Hong_Kong"

_actor_timezone: ContextVar[str | None] = ContextVar(
    "vestry_actor_timezone",
    default=None,
)
_turn_business_date: ContextVar[date | None] = ContextVar(
    "vestry_turn_business_date",
    default=None,
)


def set_actor_timezone(tz_name: str | None) -> None:
    _actor_timezone.set(tz_name)


def get_actor_timezone() -> str | None:
    return _actor_timezone.get()


@contextmanager
def actor_timezone_scope(tz_name: str | None) -> Iterator[None]:
    token = _actor_timezone.set(tz_name)
    try:
        yield
    finally:
        _actor_timezone.reset(token)


@contextmanager
def business_date_scope(as_of: date) -> Iterator[None]:
    token = _turn_business_date.set(as_of)
    try:
        yield
    finally:
        _turn_business_date.reset(token)


def resolve_ledger_timezone(tz: str | ZoneInfo | None = None) -> ZoneInfo:
    """Resolve an IANA timezone, falling back to actor ContextVar then default."""
    if isinstance(tz, ZoneInfo):
        return tz
    candidate = tz if isinstance(tz, str) and tz.strip() else get_actor_timezone()
    if not candidate or not str(candidate).strip():
        candidate = DEFAULT_LEDGER_TIMEZONE
    try:
        return ZoneInfo(str(candidate).strip())
    except ZoneInfoNotFoundError:
        return ZoneInfo(DEFAULT_LEDGER_TIMEZONE)


def normalize_timezone_name(tz_name: str | None) -> str:
    """Validate and normalize an IANA timezone name."""
    if tz_name is None or not str(tz_name).strip():
        return DEFAULT_LEDGER_TIMEZONE
    normalized = str(tz_name).strip()
    try:
        ZoneInfo(normalized)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"invalid timezone: {normalized}") from exc
    return normalized


def ledger_business_date(
    now: datetime | None = None,
    *,
    tz: str | ZoneInfo | None = None,
) -> date:
    """Return the current ledger calendar date in the active business timezone.

    ``now`` is injectable so date-sensitive writes are deterministic in tests.
    When ``tz`` is omitted, read the actor ContextVar then
    ``DEFAULT_LEDGER_TIMEZONE``.
    """
    pinned = _turn_business_date.get()
    if now is None and pinned is not None:
        return pinned
    effective_now = now or datetime.now(timezone.utc)
    if effective_now.tzinfo is None or effective_now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return effective_now.astimezone(resolve_ledger_timezone(tz)).date()
