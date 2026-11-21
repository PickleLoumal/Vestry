"""One account-maintenance worker: commit wakeups, business dates, and recovery."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from vestry.logging import get_logger

logger = get_logger(__name__)
RECOVERY_SECONDS = 3600


def next_business_midnight(timezone: str, *, now: datetime | None = None) -> datetime:
    local = (now or datetime.now(UTC)).astimezone(ZoneInfo(timezone))
    return datetime.combine(
        local.date() + timedelta(days=1), time(), tzinfo=local.tzinfo
    )


class AccountMaintenance:
    """Coalesce wakeups; repository locks and occurrence keys own posting safety."""

    def __init__(
        self,
        *,
        post: Callable[[set[str] | None], Awaitable[datetime | None]],
        refresh: Callable[[], Awaitable[None]],
        ensure_transport: Callable[[], Awaitable[None]],
        enabled: Callable[[], bool],
    ) -> None:
        self._post = post
        self._refresh = refresh
        self._ensure_transport = ensure_transport
        self._enabled = enabled
        self._changed = asyncio.Event()
        self._changed.set()
        self._owners: set[str] | None = None

    def wake(self, owner: str | None = None) -> None:
        if owner is None:
            self._owners = None
        elif self._owners is not None:
            self._owners.add(owner)
        self._changed.set()

    async def run(self) -> None:
        from vestry.desktop.lifecycle import admission

        next_post_at = 0.0
        next_refresh_at = 0.0
        next_transport_at = 0.0
        while True:
            with admission.background_activity() as admitted:
                if admitted:
                    now = asyncio.get_running_loop().time()
                    if now >= next_transport_at:
                        try:
                            await self._ensure_transport()
                            next_transport_at = 0.0
                        except Exception:
                            logger.exception("account_maintenance_transport_failed")
                            next_transport_at = now + 60
                    now = asyncio.get_running_loop().time()
                    if self._enabled() and (
                        self._changed.is_set() or now >= next_post_at
                    ):
                        # Clear before awaiting: commits during a pass need a
                        # follow-up. A no-op pass emits no ledger mutation.
                        owners = self._owners if now < next_post_at else None
                        self._owners = set()
                        self._changed.clear()
                        if owners is None:
                            next_post_at = now + RECOVERY_SECONDS
                        try:
                            due = await self._post(owners)
                            if due is not None:
                                next_post_at = min(
                                    next_post_at,
                                    asyncio.get_running_loop().time()
                                    + max(0, (due - datetime.now(UTC)).total_seconds()),
                                )
                        except Exception:
                            logger.exception("recurring_auto_post_failed")
                    elif not self._enabled():
                        self._changed.clear()
                    now = asyncio.get_running_loop().time()
                    if now >= next_refresh_at:
                        next_refresh_at = now + 60
                        try:
                            await self._refresh()
                        except Exception:
                            logger.exception("notification_maintenance_failed")
            if not admitted:
                await asyncio.sleep(2)
                continue
            now = asyncio.get_running_loop().time()
            deadlines = [next_refresh_at]
            if self._enabled():
                deadlines.append(next_post_at)
            if next_transport_at:
                deadlines.append(next_transport_at)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    self._changed.wait(), timeout=max(0, min(deadlines) - now)
                )
