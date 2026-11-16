"""Fork response and history reuse have work proportional to requested output."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest

from tests.test_chat_turn_control import _checkpoint, _completed
from tests.test_response_history_recovery_postgres import (
    history_database as _history_database,
)
from vestry.presentation.routers.agents import _execute_ws_request
from vestry.presentation.schemas.ws import ThreadForkRequestModel
from vestry.runtime.chat_history_projection import history_record_pages
from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import (
    ChatTurnControlError,
    PostgresChatTurnControl,
)
from vestry.runtime.durable_intent import DurableIntentCheckpointStore
from vestry.runtime.session_actor import SessionActor

history_database = _history_database


@pytest.mark.asyncio
@pytest.mark.parametrize("exclude", [True, False])
async def test_fork_response_only_reads_requested_turn_details(exclude):
    control = SimpleNamespace(
        thread_metadata=AsyncMock(return_value=None),
        protocol_records=AsyncMock(return_value=()),
    )
    actor = SessionActor(
        "00000000-0000-4000-8000-000000000001",
        owner_user_id="owner",
        coordinator=SimpleNamespace(),
        event_store=SimpleNamespace(),
        turn_control=control,
    )
    turns = tuple(
        SimpleNamespace(id=f"turn-{index}", wire=lambda **kwargs: kwargs)
        for index in range(1000)
    )
    fork = SimpleNamespace(
        created_at=datetime.now(UTC),
        thread_id="child",
        session_id="child",
        forked_from_id=actor.session_id,
        turns=turns,
        preview="fork-bounded preview",
    )
    actor.submit = AsyncMock(
        return_value=SimpleNamespace(error=None, result={"fork": fork})
    )
    request = ThreadForkRequestModel.model_validate(
        {
            "id": "fork",
            "method": "thread/fork",
            "params": {
                "threadId": actor.session_id,
                "excludeTurns": exclude,
            },
        }
    )
    response = await _execute_ws_request(
        actor, request, actor="owner", thread_id=actor.session_id
    )
    assert response.result["thread"]["preview"] == "fork-bounded preview"
    assert len(response.result["thread"]["turns"]) == (0 if exclude else 1000)
    assert control.protocol_records.await_count == (0 if exclude else 1)
    if not exclude:
        control.protocol_records.assert_awaited_once_with(
            user_id="owner", thread_id="child", turn_ids=tuple(t.id for t in turns)
        )


@pytest.mark.asyncio
async def test_fork_inherits_only_valid_terminal_indexes_atomically(
    history_database, monkeypatch
):
    conn, memory = history_database

    @asynccontextmanager
    async def transaction_connection(**kwargs):
        async with conn.transaction(**kwargs):
            yield conn

    memory._transaction_connection = transaction_connection
    control = PostgresChatTurnControl(
        memory=memory, event_store=ChatRunEventStore(memory=memory)
    )
    await conn.execute(
        "INSERT INTO rag_session_meta(user_id,session_id,title) "
        "VALUES('user-1','thread-1','synthetic')"
    )

    async def start(turn_id, text):
        admission = await control.admit_start(
            checkpoint=_checkpoint(turn_id),
            lease_id=str(uuid4()),
            kind="regular",
            client_user_message_id=f"client-{turn_id}",
            input_items=({"type": "text", "text": text},),
        )
        return admission.turn

    for index in range(3):
        turn = await start(f"turn-{index}", text=f"input-{index}")
        records = await control.commit_terminal(
            user_id="user-1",
            thread_id="thread-1",
            turn_id=turn.id,
            items=(),
            terminal=_completed(turn.id),
        )
        await ChatProtocolProjector(control).project_batch(
            records, user_id="user-1", thread_id="thread-1"
        )
        await DurableIntentCheckpointStore(memory=memory).complete(
            user_id="user-1", session_id="thread-1", run_id=turn.id, lease_id=None
        )
    active = await start("active", text="running")
    await conn.execute(
        "UPDATE chat_turn_history SET projector_version=0 WHERE turn_id='turn-2'"
    )

    async def fork(child, source="thread-1", before=None, owner="user-1"):
        return await control.fork_thread(
            user_id=owner,
            source_thread_id=source,
            new_thread_id=child,
            metadata={"preview": "must not survive outside fork boundary"},
            last_turn_id=None,
            before_turn_id=before,
        )

    first = await fork("child", before=active.id)
    assert first.preview == "input-0"
    assert first.turn_ids == ("turn-0", "turn-1", "turn-2")
    copied = await conn.fetch(
        "SELECT turn_id,projector_version,through_sequence,replay_sequences "
        "FROM chat_turn_history WHERE thread_id='child' ORDER BY turn_id"
    )
    assert [row["turn_id"] for row in copied] == ["turn-0", "turn-1"]
    assert copied == await conn.fetch(
        "SELECT turn_id,projector_version,through_sequence,replay_sequences "
        "FROM chat_turn_history WHERE thread_id='thread-1' "
        "AND turn_id IN ('turn-0','turn-1') ORDER BY turn_id"
    )
    nested = await fork("nested", source="child", before="turn-1")
    assert nested.turn_ids == ("turn-0",)
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM chat_turn_history WHERE thread_id='nested'"
        )
        == 1
    )
    assert (await fork("empty", before="turn-0")).preview == ""
    await fork("with-active")
    assert not await conn.fetchval(
        "SELECT EXISTS(SELECT 1 FROM chat_turn_history "
        "WHERE thread_id='with-active' AND turn_id='active')"
    )
    with pytest.raises(ChatTurnControlError):
        await fork("unauthorized", owner="other-owner")
    assert not await conn.fetchval(
        "SELECT EXISTS(SELECT 1 FROM chat_turns WHERE session_id='unauthorized')"
    )
    await conn.execute(
        "ALTER TABLE chat_turn_history ADD CONSTRAINT synthetic_write_failure "
        "CHECK(thread_id != 'rollback')"
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await fork("rollback")
    for table, column in (
        ("chat_turns", "session_id"),
        ("chat_protocol_records", "thread_id"),
        ("rag_session_meta", "session_id"),
        ("chat_thread_forks", "thread_id"),
    ):
        assert not await conn.fetchval(
            f"SELECT EXISTS(SELECT 1 FROM {table} WHERE {column}='rollback')"
        )

    async def forbidden_materialization(*_args, **_kwargs):
        pytest.fail("Fork rebuilt an already valid terminal history index")

    monkeypatch.setattr(
        "vestry.runtime.chat_history_projection.materialize_turn_history",
        forbidden_materialization,
    )

    async def replay(thread):
        return [
            (r.sequence, r.payload)
            async for page in history_record_pages(
                memory, "user-1", thread, turn_ids=("turn-0", "turn-1")
            )
            for r in page
        ]

    assert await replay("child") == await replay("thread-1")
