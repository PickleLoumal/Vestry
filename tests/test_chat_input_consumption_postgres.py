"""Canonical inbox consumption survives crashes and lossy model compaction."""

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import _FakeResponsesClient, _tool_snapshot
from tests.test_response_history_recovery_postgres import (
    history_database as _history_database,
)
from tests.test_response_history_storage_postgres import checkpoint
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import (
    ChatTurnControlError,
    PostgresChatTurnControl,
)
from vestry.runtime.durable_intent import DurableIntentCheckpointStore
from vestry.runtime.loop.model_loop import ModelToolLoop
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.session_actor import SessionActor, TurnStartOp

history_database = _history_database


async def setup_case(memory, *, consumed=1, compacted=True):
    events = ChatRunEventStore(memory=memory)
    control = PostgresChatTurnControl(memory=memory, event_store=events)
    saved = checkpoint(frontier=7, count=0).model_copy(
        update={
            "loop_state": ResponsesLoopState.create(
                turn_index=2,
                frontier_revision=7,
                consumed_input_ordinal=consumed,
                compaction_count=int(compacted),
                response_items=(),
                compaction_initial_input=({"role": "user", "content": "Continue"},),
            ),
        }
    )
    from uuid import uuid4

    lease = str(uuid4())
    await control.admit_start(
        checkpoint=saved.model_copy(
            update={"phase": "admitted", "frontier_index": 0, "loop_state": None}
        ),
        lease_id=lease,
        kind="regular",
        client_user_message_id=None,
        input_items=({"type": "text", "text": "Continue"},),
    )
    store = DurableIntentCheckpointStore(memory=memory)
    assert await store.save(saved, lease_id=lease)
    actor = SessionActor(
        "session",
        owner_user_id="owner",
        coordinator=SimpleNamespace(),
        event_store=events,
        turn_control=control,
    )
    return SimpleNamespace(
        saved=saved, lease=lease, store=store, actor=actor, control=control
    )


def recovery_op(case, saved=None):
    saved = saved or case.saved
    return TurnStartOp(
        kind="turn/start",
        query="Continue",
        actor="owner",
        user_id="owner",
        provider="openai",
        provider_model="gpt-test",
        run_id="run",
        intent_resume=saved.resume_payload(lease_id=case.lease),
    )


async def restore_inputs(case, saved=None):
    op = recovery_op(case, saved)
    return await case.actor._restore_committed_inputs(
        payload=op.intent_resume, run_id=op.run_id, user_id=op.user_id
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("client_id", [None, "client-steer"])
async def test_consumption_cursor_survives_crash_and_compacted_away_inputs(
    history_database, client_id
):
    conn, memory = history_database
    case = await setup_case(memory)
    for index in range(2):
        await case.control.steer(
            user_id="owner",
            thread_id="session",
            expected_turn_id="run",
            client_user_message_id=f"{client_id}-{index}" if client_id else None,
            input_items=({"type": "text", "text": "same wording"},),
        )
    await case.control.drain_pending_inputs(
        user_id="owner", thread_id="session", turn_id="run"
    )
    before = await conn.fetchrow(
        "SELECT checkpoint_hash, frontier_index FROM rag_intent_checkpoints"
    )
    payload, missing = await restore_inputs(case)
    assert [item.ordinal for item in missing] == [2]
    assert missing[0].item_id == "run:user:2"
    # Crash before saving a new frontier: the same canonical receipt is recovered.
    assert (await restore_inputs(case))[1] == missing
    assert (
        await conn.fetchrow(
            "SELECT checkpoint_hash, frontier_index FROM rag_intent_checkpoints"
        )
        == before
    )
    pending = list(missing)

    async def source():
        items = tuple(pending)
        pending.clear()
        return items

    committed = []

    async def persist(state):
        candidate = case.saved.model_copy(
            update={
                "frontier_index": state.frontier_index,
                "loop_state": state.loop_state,
                "next_input": state.next_input,
                "previous_response_id": state.previous_response_id,
                "continuation_state": state.continuation_state,
            }
        )
        assert await case.store.save(candidate, lease_id=case.lease)
        committed.append(candidate)

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("Done"),
                ResponseCompleted(response_id="done", usage={}),
            ]
        ]
    )
    _ = [
        event
        async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({})
        ).run(
            model="gpt-test",
            input=[],
            resume_state=payload["loop_state"],
            resume_frontier_index=payload["frontier_index"],
            metadata={"run_id": "run", "provider": "openai"},
            pending_input_source=source,
            frontier_checkpoint_sink=persist,
        )
    ]
    assert str(client.create_calls[0]["input"]).count("same wording") == 1
    assert committed[-1].frontier_index == 8
    assert committed[-1].loop_state.consumed_input_ordinal == 2
    assert committed[-1].loop_state.frontier_revision == 8
    restored = await case.store.read_checkpoint(
        user_id="owner", session_id="session", run_id="run"
    )
    assert (await restore_inputs(case, restored))[1] == ()


@pytest.mark.asyncio
async def test_legacy_anonymous_steer_fails_once_without_provider_or_recovery_loop(
    history_database, monkeypatch
):
    _conn, memory = history_database
    case = await setup_case(memory, consumed=None, compacted=False)
    # Anonymous initial input alone is unambiguous and does not block recovery.
    assert (await restore_inputs(case))[1] == ()
    await case.control.steer(
        user_id="owner",
        thread_id="session",
        expected_turn_id="run",
        client_user_message_id=None,
        input_items=({"type": "text", "text": "legacy amendment"},),
    )
    await case.control.drain_pending_inputs(
        user_id="owner", thread_id="session", turn_id="run"
    )
    with pytest.raises(ChatTurnControlError, match="cannot safely restore"):
        await restore_inputs(case)
    invoked = AsyncMock(
        side_effect=AssertionError("ambiguous recovery must not invoke a model")
    )
    case.actor._coordinator = SimpleNamespace(stream=invoked)
    retries = []
    monkeypatch.setattr(case.actor, "_schedule_continuation_recovery", retries.append)
    from vestry.runtime.loop.context import TURN_RESUME_SCHEMA_VERSION

    op = replace(
        recovery_op(case),
        runtime_metadata={
            "turn_resume_schema_version": TURN_RESUME_SCHEMA_VERSION,
            "timezone": "UTC",
            "business_date": "2026-11-15",
        },
    )
    await case.actor._run_turn(op)
    invoked.assert_not_called()
    assert retries == []
    assert not await case.store.exists_active(
        user_id="owner", session_id="session", run_id="run"
    )
    turn = await case.control.get_turn(
        user_id="owner", thread_id="session", turn_id="run"
    )
    assert turn.status.value == "failed"
    assert [
        item.ordinal
        for item in await case.control.committed_inputs(
            user_id="owner", thread_id="session", turn_id="run"
        )
    ] == [0, 1]


@pytest.mark.asyncio
async def test_v17_forward_preserves_live_v16_hashes_leases_and_approval(
    history_database,
):
    from tests.test_permission_session import _pending
    from vestry.infrastructure.runtime_store.responses_loop_state_migration import (
        migrate_responses_loop_state_v17,
        responses_loop_state_live_check,
    )
    from vestry.infrastructure.runtime_store.store import RuntimeStore
    from vestry.runtime.durable_intent import (
        DurableIntentCorruption,
        stable_payload_sha256,
    )
    from vestry.runtime.permission_session import PermissionSession

    conn, memory = history_database
    case = await setup_case(memory, consumed=0, compacted=False)
    raw = json.loads(
        await conn.fetchval("SELECT checkpoint FROM rag_intent_checkpoints")
    )
    pending = PermissionSession.serialize_pending(_pending())
    for payload in (raw, pending):
        payload["loop_state"]["schema_version"] = 16
        payload["loop_state"].pop("consumed_input_ordinal")
        payload["loop_state"].pop("frontier_revision")
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET checkpoint=$1::jsonb, checkpoint_hash=$2",
        json.dumps(raw),
        stable_payload_sha256(raw),
    )
    await conn.execute(
        """INSERT INTO rag_tool_continuations
        (user_id,session_id,run_id,call_id,snapshot)
        VALUES('dev-token','sess-perm-1','run-perm-1','call-perm-1',$1::jsonb)""",
        json.dumps(pending),
    )
    for table, column in (
        ("rag_intent_checkpoints", "checkpoint"),
        ("rag_tool_continuations", "snapshot"),
    ):
        await conn.execute(
            f"ALTER TABLE {table} DROP CONSTRAINT {table}_loop_state_v17_live"
        )
        await conn.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_loop_state_v16_live "
            + responses_loop_state_live_check(column=column, version=16)
        )
    before = await conn.fetchrow("SELECT * FROM rag_intent_checkpoints")
    approval_before = await conn.fetchrow("SELECT * FROM rag_tool_continuations")
    assert await migrate_responses_loop_state_v17(memory)
    assert not await migrate_responses_loop_state_v17(memory)
    assert await conn.fetchrow("SELECT * FROM rag_intent_checkpoints") == before
    assert (
        await conn.fetchrow("SELECT * FROM rag_tool_continuations") == approval_before
    )
    decoded = await case.store.read_checkpoint(
        user_id="owner", session_id="session", run_id="run"
    )
    assert decoded.loop_state.schema_version == 17
    assert decoded.loop_state.consumed_input_ordinal is None
    assert decoded.loop_state.frontier_revision is None
    assert (
        await conn.fetchval("SELECT checkpoint_hash FROM rag_intent_checkpoints")
        == before["checkpoint_hash"]
    )
    assert await RuntimeStore.resolve_tool_continuation(
        memory,
        session_id="sess-perm-1",
        call_id="call-perm-1",
        user_id="dev-token",
        approved=True,
    )
    assert await case.store.save(
        case.saved.model_copy(update={"frontier_index": 8}), lease_id=case.lease
    )
    changed = json.loads(
        await conn.fetchval("SELECT checkpoint FROM rag_intent_checkpoints")
    )
    assert changed["loop_state"]["schema_version"] == 17
    changed["loop_state"]["schema_version"] = 16
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET checkpoint=$1::jsonb", json.dumps(changed)
    )
    with pytest.raises(DurableIntentCorruption, match="hash"):
        await case.store.read_checkpoint(
            user_id="owner", session_id="session", run_id="run"
        )
