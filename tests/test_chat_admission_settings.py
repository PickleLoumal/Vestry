"""Thread settings are part of accepted input, never a preflight write."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.runtime.chat_turn_control import InMemoryChatTurnControl
from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
from vestry.runtime.session_actor import SessionActor, TurnStartOp


class _IntentStore(NullDurableIntentCheckpointStore):
    async def admit(self, *_args, **_kwargs):
        return True


def actor_case():
    control = InMemoryChatTurnControl(
        intent_store=_IntentStore(), event_store=SimpleNamespace()
    )
    actor = SessionActor(
        "thread",
        owner_user_id="owner",
        coordinator=SimpleNamespace(),
        event_store=SimpleNamespace(),
        turn_control=control,
    )
    actor._admission_runtime_metadata = AsyncMock(return_value={})
    actor._run_turn = AsyncMock()
    op = TurnStartOp(
        kind="turn/start",
        actor="owner",
        user_id="owner",
        query="request",
        provider="custom",
        provider_model="requested-model",
    )
    return actor, control, op


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["attachments", "context"])
async def test_rejected_admission_does_not_change_thread_settings(stage):
    actor, control, op = actor_case()
    original = {"model": "previous-model", "modelProvider": "custom"}
    await control.replace_thread_metadata(
        user_id="owner", thread_id="thread", metadata=original
    )
    failure = AsyncMock(side_effect=RuntimeError("input rejected"))
    if stage == "attachments":
        actor._commit_attachments = failure
    else:
        actor._admission_runtime_metadata = failure
    with pytest.raises(RuntimeError, match="input rejected"):
        await actor._admit_turn_start(op)
    assert (
        await control.thread_metadata(user_id="owner", thread_id="thread") == original
    )


@pytest.mark.asyncio
async def test_admission_does_not_hydrate_transcript_to_update_settings(monkeypatch):
    actor, control, op = actor_case()
    read = AsyncMock(side_effect=AssertionError("full history read"))
    monkeypatch.setattr(InMemoryChatTurnControl, "protocol_records", read)
    await actor._admit_turn_start(op)
    await actor._active_turn
    assert (await control.thread_metadata(user_id="owner", thread_id="thread"))[
        "model"
    ] == "requested-model"
    read.assert_not_awaited()


@pytest.mark.asyncio
async def test_runtime_config_read_does_not_create_sticky_settings():
    actor, control, _ = actor_case()
    config = await actor.thread_runtime_config()
    assert config["model"]
    assert await control.thread_metadata(user_id="owner", thread_id="thread") is None


@pytest.fixture
async def postgres():
    import os
    from contextlib import asynccontextmanager
    from uuid import uuid4

    import asyncpg

    from vestry.infrastructure.runtime_store.store import RuntimeStore
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.chat_turn_control import PostgresChatTurnControl

    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    conn = await asyncpg.connect(dsn)
    schema = "admission_settings_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}", public')
    await RuntimeStore()._create_table_if_needed(conn)

    @asynccontextmanager
    async def connection():
        yield conn

    memory = SimpleNamespace(_connection=connection)
    control = PostgresChatTurnControl(
        memory=memory, event_store=ChatRunEventStore(memory=memory)
    )
    try:
        yield conn, control
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


async def admit(control, metadata):
    from uuid import uuid4

    from vestry.runtime.durable_intent import IntentFrontierCheckpoint

    return await control.admit_start(
        checkpoint=IntentFrontierCheckpoint(
            phase="admitted",
            run_id="run",
            session_id="thread",
            user_id="owner",
            actor="owner",
            query="request",
            provider="custom",
            provider_model="requested-model",
            runtime_metadata={},
            frontier_index=0,
        ),
        lease_id=str(uuid4()),
        kind="regular",
        client_user_message_id="client",
        input_items=({"type": "text", "text": "request"},),
        thread_metadata=metadata,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["start", "steer"])
async def test_input_and_settings_commit_or_rollback_together(
    postgres, monkeypatch, stage
):
    conn, control = postgres
    previous = {"model": "previous"}
    await control.replace_thread_metadata(
        user_id="owner", thread_id="thread", metadata=previous
    )
    await control.replace_thread_metadata(
        user_id="foreign", thread_id="thread", metadata=previous
    )
    if stage == "steer":
        await admit(control, previous)
    before = await conn.fetch("SELECT * FROM chat_turn_inputs ORDER BY ordinal")
    save = control._replace_thread_metadata_on_connection

    async def fail(conn, **kwargs):
        await save(conn, **kwargs)
        raise RuntimeError("after settings write")

    monkeypatch.setattr(control, "_replace_thread_metadata_on_connection", fail)

    async def submit():
        if stage == "start":
            return await admit(control, {"model": "accepted"})
        return await control.steer(
            user_id="owner",
            thread_id="thread",
            expected_turn_id="run",
            client_user_message_id="next",
            input_items=({"type": "text", "text": "next"},),
            thread_metadata={"model": "accepted"},
        )

    with pytest.raises(RuntimeError, match="after settings write"):
        await submit()
    assert (
        await control.thread_metadata(user_id="owner", thread_id="thread") == previous
    )
    assert await conn.fetch("SELECT * FROM chat_turn_inputs ORDER BY ordinal") == before
    if stage == "start":
        assert await conn.fetchval("SELECT count(*) FROM rag_intent_checkpoints") == 0
        assert await conn.fetchval("SELECT count(*) FROM chat_turns") == 0
    monkeypatch.setattr(control, "_replace_thread_metadata_on_connection", save)
    await submit()
    assert await control.thread_metadata(user_id="owner", thread_id="thread") == {
        "model": "accepted"
    }
    assert (
        await control.thread_metadata(user_id="foreign", thread_id="thread") == previous
    )
