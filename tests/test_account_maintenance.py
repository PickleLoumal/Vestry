import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from vestry.notifications.maintenance import AccountMaintenance, next_business_midnight


async def wait_until(predicate):
    async with asyncio.timeout(1):
        while not predicate():
            await asyncio.sleep(0.001)


@pytest.mark.asyncio
async def test_first_empty_owner_scan_does_not_delay_authenticated_owner_or_burst():
    owners = []
    seen = []

    async def post(_changed_owners):
        seen.append(tuple(owners))
        return None

    worker = AccountMaintenance(
        post=post,
        refresh=AsyncMock(),
        ensure_transport=AsyncMock(),
        enabled=lambda: True,
    )
    task = asyncio.create_task(worker.run())
    try:
        await wait_until(lambda: len(seen) == 1)
        owners.append("authenticated-owner")
        for _ in range(100):
            worker.wake("authenticated-owner")
        await wait_until(lambda: len(seen) == 2)
        await asyncio.sleep(0.02)
        assert seen == [(), ("authenticated-owner",)]
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_own_posting_commit_causes_one_catchup_pass_then_quiesces():
    calls = 0

    async def post(_changed_owners):
        nonlocal calls
        calls += 1
        if calls == 1:
            worker.wake()  # Transaction emitted one coalesced recurring change.
        return datetime.now(UTC) + timedelta(days=1)

    worker = AccountMaintenance(
        post=post,
        refresh=AsyncMock(),
        ensure_transport=AsyncMock(),
        enabled=lambda: True,
    )
    task = asyncio.create_task(worker.run())
    try:
        await wait_until(lambda: calls == 2)
        await asyncio.sleep(0.02)
        assert calls == 2
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_due_timer_runs_without_another_change_event():
    calls = 0

    async def post(_changed_owners):
        nonlocal calls
        calls += 1
        return datetime.now(UTC) + (
            timedelta(milliseconds=10) if calls == 1 else timedelta(days=1)
        )

    worker = AccountMaintenance(
        post=post,
        refresh=AsyncMock(),
        ensure_transport=AsyncMock(),
        enabled=lambda: True,
    )
    task = asyncio.create_task(worker.run())
    try:
        await wait_until(lambda: calls == 2)
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        ("2026-03-08T05:00:00+00:00", "2026-03-09T04:00:00+00:00"),
        ("2026-11-01T04:00:00+00:00", "2026-11-02T05:00:00+00:00"),
    ],
)
def test_business_date_boundary_follows_dst_not_fixed_24_hours(now, expected):
    assert next_business_midnight(
        "America/New_York", now=datetime.fromisoformat(now)
    ).astimezone(UTC) == datetime.fromisoformat(expected)


@pytest.mark.asyncio
async def test_owner_changes_do_not_postpone_another_owners_due_timer():
    seen = []

    async def post(owners):
        seen.append(owners)
        return datetime.now(UTC) + (
            timedelta(milliseconds=35) if len(seen) == 1 else timedelta(days=1)
        )

    worker = AccountMaintenance(
        post=post,
        refresh=AsyncMock(),
        ensure_transport=AsyncMock(),
        enabled=lambda: True,
    )
    task = asyncio.create_task(worker.run())
    try:
        await wait_until(lambda: len(seen) == 1)
        worker.wake("owner-a")
        worker.wake("owner-b")
        await wait_until(lambda: len(seen) == 2)
        assert seen[1] == {"owner-a", "owner-b"}
        await wait_until(lambda: len(seen) == 3)
        assert seen[2] is None  # Timer still catches every other owner.
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_listener_outage_does_not_block_due_posting_or_notification_refresh():
    calls = 0

    async def post(_owners):
        nonlocal calls
        calls += 1
        return datetime.now(UTC) + (
            timedelta(milliseconds=10) if calls == 1 else timedelta(days=1)
        )

    transport = AsyncMock(side_effect=ConnectionError("listener unavailable"))
    refresh = AsyncMock()
    worker = AccountMaintenance(
        post=post, refresh=refresh, ensure_transport=transport, enabled=lambda: True
    )
    task = asyncio.create_task(worker.run())
    try:
        await wait_until(lambda: calls == 2)
        assert refresh.await_count == 1
        assert transport.await_count == 1  # Bounded reconnect, no busy retry.
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
