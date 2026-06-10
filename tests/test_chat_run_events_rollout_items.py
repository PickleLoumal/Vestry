from __future__ import annotations

from datetime import UTC, datetime
from types import TracebackType
from typing import Any

import pytest

from vestry.runtime.chat_run_events import (
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_RESPONSE_ITEM,
    ChatRunEventStore,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    response_item_from_message,
)


class _FakeConnection:
    def __init__(self) -> None:
        self.fetch_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.fetchval_calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.fetch_calls.append((sql, args))
        run_id = str(args[0])
        session_id = str(args[1])
        user_id = args[2]
        item_kind = str(args[3])
        seqs = list(args[4])
        return [
            {
                "global_seq": index + 1,
                "run_id": run_id,
                "session_id": session_id,
                "user_id": user_id,
                "seq": seq,
                "item_kind": item_kind,
                "event": payload,
                "created_at": datetime(2026, 5, 30, tzinfo=UTC),
            }
            for index, (seq, payload) in enumerate(zip(seqs, args[5], strict=True))
        ]

    async def fetchval(self, sql: str, *args: Any) -> int:
        self.fetchval_calls.append((sql, args))
        return 3


class _ConnectionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    async def __aenter__(self) -> _FakeConnection:
        return self._conn

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


class _FakeMemory:
    def __init__(self) -> None:
        self.conn = _FakeConnection()

    def _connection(self) -> _ConnectionContext:
        return _ConnectionContext(self.conn)


@pytest.mark.asyncio
async def test_append_response_items_uses_kind_scoped_seq() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    items = [
        response_item_from_message(role="user", content="u1", run_id="run-1"),
        response_item_from_message(role="assistant", content="a1", run_id="run-1"),
    ]

    records = await store.append_response_items(
        run_id="run-1",
        session_id="session-1",
        items=items,
    )

    assert [record.item_kind for record in records] == [
        ITEM_KIND_RESPONSE_ITEM,
        ITEM_KIND_RESPONSE_ITEM,
    ]
    assert [record.seq for record in records] == [4, 5]
    sql, args = memory.conn.fetch_calls[-1]
    assert "ON CONFLICT (run_id, item_kind, seq) DO NOTHING" in sql
    assert args[3] == ITEM_KIND_RESPONSE_ITEM


@pytest.mark.asyncio
async def test_append_context_checkpoint_uses_context_checkpoint_kind() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    checkpoint = ContextCheckpointItem(
        message="Summary",
        replacement_history=[
            response_item_from_message(role="user", content="kept", run_id="r2")
        ],
        original_item_count=6,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-compact",
    )

    records = await store.append_context_checkpoint(
        run_id="run-compact",
        session_id="session-1",
        checkpoint=checkpoint,
    )

    assert len(records) == 1
    assert records[0].item_kind == ITEM_KIND_CONTEXT_CHECKPOINT
    assert records[0].seq == 4
    assert records[0].event["replacement_history"][0]["content"] == "kept"
    sql, args = memory.conn.fetch_calls[-1]
    assert "ON CONFLICT (run_id, item_kind, seq) DO NOTHING" in sql
    assert args[3] == ITEM_KIND_CONTEXT_CHECKPOINT
