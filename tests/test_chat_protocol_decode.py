"""History decoding owns no database connection and has bounded cancellation work."""

import asyncio
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from vestry.runtime import chat_turn_control as control_module
from vestry.runtime.chat_turn_control import PostgresChatTurnControl


def reader(row_count):
    held = False

    async def fetch(*_args):
        return [
            {
                "user_id": "owner",
                "thread_id": "thread",
                "turn_id": "turn",
                "sequence": index,
                "source_key": "synthetic",
                "source_sequence": index,
                "record_kind": "context_marker",
                "payload": '{"markerKind":"response_item"}',
                "context_only": True,
                "created_at": datetime.now(UTC),
            }
            for index in range(row_count)
        ]

    @asynccontextmanager
    async def connection():
        nonlocal held
        held = True
        try:
            yield SimpleNamespace(fetch=fetch)
        finally:
            held = False

    return (
        PostgresChatTurnControl(
            memory=SimpleNamespace(_connection=connection), event_store=None
        ),
        lambda: held,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["protocol_records", "_context_marker_records"])
async def test_reads_release_connection_before_decoding_and_keep_order(
    monkeypatch, method
):
    control, held = reader(600)
    loop_thread = threading.get_ident()
    decode = control_module._protocol_record_from_row

    def checked(row):
        assert not held()
        assert threading.get_ident() != loop_thread
        return decode(row)

    monkeypatch.setattr(control_module, "_protocol_record_from_row", checked)
    records = await getattr(control, method)(user_id="owner", thread_id="thread")
    assert [record.sequence for record in records] == list(range(600))


@pytest.mark.asyncio
async def test_cancelled_decode_does_not_schedule_remaining_batches(monkeypatch):
    control, held = reader(600)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    released = threading.Event()
    finished = threading.Event()
    decoded = []
    decode = control_module._protocol_record_from_row

    def blocked(row):
        if not decoded:
            loop.call_soon_threadsafe(started.set)
            assert released.wait(2), "test did not release the decode worker"
        decoded.append(row["sequence"])
        result = decode(row)
        if len(decoded) == 256:
            finished.set()
        return result

    monkeypatch.setattr(control_module, "_protocol_record_from_row", blocked)
    task = asyncio.create_task(
        control.protocol_records(user_id="owner", thread_id="thread")
    )
    try:
        # This event can be observed while the worker is blocked: the loop is free.
        await asyncio.wait_for(started.wait(), 2)
        assert not held()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        released.set()
        assert await asyncio.to_thread(finished.wait, 2)
    assert decoded == list(range(256))
