"""One scoped input identity across delivery loss, terminal state and actors."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import (
    ChatTurnControlError,
    InMemoryChatTurnControl,
    PostgresChatTurnControl,
)
from vestry.runtime.contracts import RunCompletedEvent, RunInterruptedEvent, RunOutput
from vestry.runtime.durable_intent import (
    IntentFrontierCheckpoint,
    NullDurableIntentCheckpointStore,
)
from vestry.runtime.session_actor import SessionActor, TurnStartOp, TurnSteerOp


class IntentStore(NullDurableIntentCheckpointStore):
    async def admit(self, *_args, **_kwargs):
        return True


@pytest.fixture(params=["memory", "postgres"])
async def case(request):
    if request.param == "memory":
        events = SimpleNamespace(
            append_thread_items=AsyncMock(return_value=[]),
            commit_terminal=AsyncMock(return_value=[]),
        )
        yield SimpleNamespace(
            control=InMemoryChatTurnControl(
                intent_store=IntentStore(), event_store=events
            ),
            events=events,
            memory=None,
        )
        return
    import asyncpg

    from vestry.infrastructure.runtime_store.store import RuntimeStore

    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    schema = "input_admission_" + uuid4().hex
    admin = await asyncpg.connect(dsn)
    await admin.execute(f'CREATE SCHEMA "{schema}"')
    pool = await asyncpg.create_pool(
        dsn,
        min_size=1,
        max_size=8,
        command_timeout=10,
        server_settings={"search_path": schema + ",public"},
    )

    @asynccontextmanager
    async def connection():
        async with pool.acquire() as conn:
            yield conn

    memory = SimpleNamespace(_connection=connection)
    events = ChatRunEventStore(memory=memory)
    try:
        async with connection() as conn:
            await RuntimeStore()._create_table_if_needed(conn)
        yield SimpleNamespace(
            control=PostgresChatTurnControl(memory=memory, event_store=events),
            events=events,
            memory=memory,
        )
    finally:
        await pool.close()
        await admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await admin.close()


def inputs(text="request"):
    return ({"type": "text", "text": text},)


async def start(
    case,
    *,
    client="client",
    text="request",
    user="owner",
    thread="thread",
    metadata=None,
):
    return await case.control.admit_start(
        checkpoint=IntentFrontierCheckpoint(
            phase="admitted",
            run_id=str(uuid4()),
            session_id=thread,
            user_id=user,
            actor=user,
            query=text,
            provider="custom",
            provider_model="model",
            runtime_metadata={},
            frontier_index=0,
        ),
        lease_id=str(uuid4()),
        kind="regular",
        client_user_message_id=client,
        input_items=inputs(text),
        thread_metadata=metadata,
    )


async def steer(case, turn_id, *, client="steer", text="follow up", metadata=None):
    return await case.control.steer(
        user_id="owner",
        thread_id="thread",
        expected_turn_id=turn_id,
        client_user_message_id=client,
        input_items=inputs(text),
        thread_metadata=metadata,
    )


async def finish(case, turn, *, interrupted=False):
    if interrupted:
        terminal = RunInterruptedEvent(run_id=turn.id, sequence=0)
    else:
        answer = AnswerAttributor.compile(
            raw_markdown="Done",
            evidence=AttributionRunSnapshot(run_id=turn.id, session_id="thread"),
        )
        terminal = RunCompletedEvent(
            run_id=turn.id,
            sequence=0,
            output=RunOutput(document=answer.document, attribution=answer.attribution),
            final_response_identity={
                "response_id": None,
                "item_id": turn.id + ":assistant",
                "output_index": 0,
                "provider_turn": 0,
                "phase": "final_answer",
            },
        )
    await case.control.commit_terminal(
        user_id="owner",
        thread_id="thread",
        turn_id=turn.id,
        items=(),
        terminal=terminal,
    )


def actor_case(case, *, input_items=None, client="client"):
    actor = SessionActor(
        "thread",
        owner_user_id="owner",
        coordinator=SimpleNamespace(),
        event_store=case.events,
        turn_control=case.control,
    )
    actor._admission_runtime_metadata = AsyncMock(return_value={})
    actor._run_turn = AsyncMock()
    op = TurnStartOp(
        kind="turn/start",
        actor="owner",
        user_id="owner",
        query="request",
        provider="custom",
        provider_model="model",
        client_user_message_id=client,
        input_items=input_items or inputs(),
    )
    return actor, op


@pytest.mark.asyncio
async def test_lost_receipt_before_publication_does_not_append_a_second_input(case):
    actor, op = actor_case(case)
    first = await actor._admit_turn_start(op)
    await actor._active_turn
    snapshot = await case.control.replay_snapshot(user_id="owner", thread_id="thread")
    assert snapshot.visible_turn_ids == () and snapshot.active_turn_id is None
    repeated = await actor._admit_turn_start(
        replace(op, provider_model="must-not-apply")
    )
    assert repeated.replayed and repeated.turn.id == first.turn.id
    actor._run_turn.assert_awaited_once()
    actor._admission_runtime_metadata.assert_awaited_once()
    assert (await case.control.thread_metadata(user_id="owner", thread_id="thread"))[
        "model"
    ] == "model"
    drained = await case.control.drain_pending_inputs(
        user_id="owner",
        thread_id="thread",
        turn_id=first.turn.id,
    )
    assert drained.inputs == ()


@pytest.mark.asyncio
async def test_concurrent_first_input_has_one_receipt_and_one_turn(case):
    admissions = await asyncio.gather(*(start(case) for _ in range(12)))
    assert sum(not value.replayed for value in admissions) == 1
    assert len({value.turn.id for value in admissions}) == 1
    assert (
        len(await case.control.thread_turn_ids(user_id="owner", thread_id="thread"))
        == 1
    )


@pytest.mark.asyncio
async def test_concurrent_steers_and_start_redelivery_share_input_identity(case):
    first = await start(case)
    actors = [
        actor_case(case, input_items=inputs("follow up"), client="steer")[0]
        for _ in range(8)
    ]
    start_op = TurnStartOp(
        kind="turn/start",
        actor="owner",
        user_id="owner",
        query="follow up",
        provider="custom",
        provider_model="model",
        client_user_message_id="steer",
        input_items=inputs("follow up"),
    )
    steer_op = TurnSteerOp(
        kind="turn/steer",
        actor="owner",
        user_id="owner",
        expected_turn_id=first.turn.id,
        client_user_message_id="steer",
        input_items=inputs("follow up"),
    )
    admissions = await asyncio.gather(
        *(
            actor._admit_turn_start(start_op)
            if index % 2
            else actor._steer_turn(steer_op)
            for index, actor in enumerate(actors)
        )
    )
    assert sum(not value.replayed for value in admissions) == 1
    assert {value.turn.id for value in admissions} == {first.turn.id}
    drained = await case.control.drain_pending_inputs(
        user_id="owner",
        thread_id="thread",
        turn_id=first.turn.id,
    )
    assert [item.client_user_message_id for item in drained.inputs] == ["steer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupted", [False, True])
async def test_terminal_receipt_does_not_restart_or_rewrite_settings(case, interrupted):
    first = await start(case, metadata={"model": "original"})
    await finish(case, first.turn, interrupted=interrupted)
    actor, op = actor_case(case)
    repeated = await actor._admit_turn_start(op)
    assert repeated.replayed and repeated.turn.id == first.turn.id
    assert repeated.turn.status == ("interrupted" if interrupted else "completed")
    actor._run_turn.assert_not_called()
    actor._admission_runtime_metadata.assert_not_called()
    assert await case.control.thread_metadata(user_id="owner", thread_id="thread") == {
        "model": "original"
    }
    assert await case.control.active_turn(user_id="owner", thread_id="thread") is None


@pytest.mark.asyncio
async def test_actor_rpc_replays_the_actual_terminal_receipt(case):
    actor, op = actor_case(case)
    actor._reconciled = True
    await actor.ensure_started()
    try:
        first = await actor.submit(op)
        assert first.result["replayed"] is False
        await actor._active_turn
        accepted = await case.control.get_turn(
            user_id="owner", thread_id="thread", turn_id=first.result["turn"]["id"]
        )
        await finish(case, accepted)
        repeated = await actor.submit(op)
        assert repeated.error is None
        assert repeated.result["replayed"] is True
        assert repeated.result["turn"]["status"] == "completed"
        assert repeated.result["turn"]["id"] == accepted.id
        assert repeated.result["turn"]["completedAt"] is not None
        actor._run_turn.assert_awaited_once()
    finally:
        actor._loop_task.cancel()
        await asyncio.gather(actor._loop_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_cancelled_steer_receipt_is_not_a_new_user_retry(case):
    first = await start(case)
    await steer(case, first.turn.id)
    await finish(case, first.turn, interrupted=True)
    repeated = await steer(case, "stale-expected-turn")
    assert repeated.replayed and repeated.turn.status == "interrupted"
    assert await case.control.active_turn(user_id="owner", thread_id="thread") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["start", "steer"])
async def test_client_id_conflict_is_rejected_without_settings_or_input_changes(
    case, entry
):
    first = await start(case, metadata={"model": "accepted"})
    with pytest.raises(ChatTurnControlError) as conflict:
        if entry == "start":
            await start(case, text="different input", metadata={"model": "rejected"})
        else:
            await steer(
                case,
                first.turn.id,
                client="client",
                text="different input",
                metadata={"model": "rejected"},
            )
    assert conflict.value.code == "CLIENT_MESSAGE_CONFLICT"
    assert await case.control.thread_metadata(user_id="owner", thread_id="thread") == {
        "model": "accepted"
    }
    assert (
        await case.control.drain_pending_inputs(
            user_id="owner", thread_id="thread", turn_id=first.turn.id
        )
    ).inputs == ()


@pytest.mark.asyncio
async def test_same_client_id_is_scoped_by_user_and_thread(case):
    receipts = await asyncio.gather(
        start(case),
        start(case, user="other-user", text="private input"),
        start(case, thread="other-thread", text="another input"),
    )
    assert len({item.turn.id for item in receipts}) == 3
    assert all(not item.replayed for item in receipts)
    assert (
        await case.control.input_admission(
            user_id="unknown-user",
            thread_id="thread",
            client_user_message_id="client",
            input_items=inputs(),
        )
        is None
    )


@pytest.mark.asyncio
async def test_anonymous_inputs_are_not_deduplicated(case):
    first = await start(case, client=None)
    repeated = await steer(case, first.turn.id, client=None, text="request")
    assert not repeated.replayed
    assert (
        len(
            (
                await case.control.drain_pending_inputs(
                    user_id="owner", thread_id="thread", turn_id=first.turn.id
                )
            ).inputs
        )
        == 1
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("conflicting", [False, True])
async def test_concurrent_attachment_receipts_keep_the_winners_files(
    case, tmp_path, conflicting
):
    from io import BytesIO

    from vestry.analysis_runtime import AnalysisExecutionPolicy
    from vestry.analysis_runtime.workspace_store import AnalysisWorkspaceStore

    first = await start(case)
    fs = AnalysisWorkspaceStore(tmp_path, policy=AnalysisExecutionPolicy())
    fs.stage_session_data_file(
        "scope",
        source_id="attachment:shared",
        relative_path="attachments/shared.txt",
        media_type="text/plain",
        handle=BytesIO(b"shared"),
        metadata={"kind": "chat_file", "name": "shared.txt"},
    )
    prepared, release, peer_started = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Workspace:
        async def commit_staged_session_data_files(self, **kwargs):
            result = await asyncio.to_thread(
                fs.commit_staged_session_data_files,
                "scope",
                source_ids=kwargs["source_ids"],
            )
            prepared.set()
            await release.wait()
            return result

        async def rollback_session_data_files(self, **kwargs):
            await asyncio.to_thread(
                fs.rollback_session_data_files, "scope", source_ids=kwargs["source_ids"]
            )

    workspace = Workspace()
    actor, _ = actor_case(case)
    peer, _ = actor_case(case)
    actor._attachment_workspace = peer._attachment_workspace = workspace
    actor._rollback_attachments = AsyncMock(wraps=actor._rollback_attachments)
    peer._rollback_attachments = AsyncMock(wraps=peer._rollback_attachments)
    peer._commit_attachments = AsyncMock(wraps=peer._commit_attachments)
    op = TurnSteerOp(
        kind="turn/steer",
        actor="owner",
        user_id="owner",
        expected_turn_id=first.turn.id,
        client_user_message_id="file-input",
        input_items=(
            *inputs("first"),
            {"type": "file", "sourceId": "attachment:shared"},
        ),
    )
    contender = replace(
        op,
        input_items=(
            *inputs("different" if conflicting else "first"),
            op.input_items[1],
        ),
    )

    async def compete():
        peer_started.set()
        return await peer._steer_turn(contender)

    initial = asyncio.create_task(actor._steer_turn(op))
    await asyncio.wait_for(prepared.wait(), 2)
    repeated = asyncio.create_task(compete())
    await peer_started.wait()
    assert not repeated.done()
    peer._commit_attachments.assert_not_called()
    release.set()
    receipt = await initial
    assert not receipt.replayed
    if conflicting:
        with pytest.raises(ChatTurnControlError) as rejected:
            await repeated
        assert rejected.value.code == "CLIENT_MESSAGE_CONFLICT"
    else:
        assert (await repeated).replayed
    actor._rollback_attachments.assert_not_called()
    peer._rollback_attachments.assert_not_called()
    assert fs.session_data_bindings("scope")
    drained = await case.control.drain_pending_inputs(
        user_id="owner", thread_id="thread", turn_id=first.turn.id
    )
    assert len(drained.inputs) == 1
    assert drained.inputs[0].input == op.input_items


@pytest.mark.asyncio
async def test_conflicting_attachment_admission_never_prepares_unaccepted_files(
    case, monkeypatch
):
    first = await start(case)
    actor, op = actor_case(
        case, input_items=(*inputs(), {"type": "file", "sourceId": "attachment:new"})
    )
    # Simulate the receipt becoming visible after preflight, at the transactional
    # recheck. The current payload must still be rejected and its files released.
    monkeypatch.setattr(
        type(case.control), "input_admission", AsyncMock(return_value=None)
    )
    actor._commit_attachments = AsyncMock(return_value=frozenset({"attachment:new"}))
    actor._rollback_attachments = AsyncMock()
    with pytest.raises(ChatTurnControlError) as conflict:
        await actor._admit_turn_start(op)
    assert conflict.value.code == "CLIENT_MESSAGE_CONFLICT"
    actor._commit_attachments.assert_not_called()
    actor._rollback_attachments.assert_not_called()
    assert (
        await case.control.active_turn(user_id="owner", thread_id="thread")
    ).id == first.turn.id


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["cancel", "write"])
async def test_preparation_and_compensation_finish_before_next_admission(
    case, monkeypatch, failure
):
    selected = (*inputs(), {"type": "file", "sourceId": "attachment:new"})
    actor, op = actor_case(case, input_items=selected)
    peer, peer_op = actor_case(case, input_items=selected)
    prepared, worker_release = asyncio.Event(), asyncio.Event()
    compensating, compensate_release = asyncio.Event(), asyncio.Event()
    peer_started = asyncio.Event()

    async def prepare(_items):
        prepared.set()
        if failure == "cancel":
            await worker_release.wait()
        return frozenset({"attachment:new"})

    async def compensate(committed):
        assert committed == frozenset({"attachment:new"})
        compensating.set()
        await compensate_release.wait()

    actor._commit_attachments = AsyncMock(side_effect=prepare)
    actor._rollback_attachments = AsyncMock(side_effect=compensate)
    peer._commit_attachments = AsyncMock(return_value=frozenset({"attachment:new"}))
    if failure == "write":
        failed = False
        if case.memory is None:
            target, method = case.control.intent_store, "admit"
        else:
            target, method = case.control, "_replace_thread_metadata_on_connection"
        original = getattr(target, method)

        async def fail_once(*args, **kwargs):
            nonlocal failed
            result = await original(*args, **kwargs)
            if not failed:
                failed = True
                raise RuntimeError("transaction write failed")
            return result

        monkeypatch.setattr(target, method, fail_once)

    async def compete():
        peer_started.set()
        return await peer._admit_turn_start(peer_op)

    original_task = asyncio.create_task(actor._admit_turn_start(op))
    await asyncio.wait_for(prepared.wait(), 2)
    if failure == "cancel":
        original_task.cancel()
        # The filesystem preparation still owns the admission lock.
        await asyncio.sleep(0)
        assert not original_task.done()
    next_task = asyncio.create_task(compete())
    await peer_started.wait()
    peer._commit_attachments.assert_not_called()
    worker_release.set()
    await asyncio.wait_for(compensating.wait(), 2)
    peer._commit_attachments.assert_not_called()
    assert not next_task.done()
    compensate_release.set()
    expected = asyncio.CancelledError if failure == "cancel" else RuntimeError
    with pytest.raises(expected):
        await original_task
    accepted = await asyncio.wait_for(next_task, 2)
    assert not accepted.replayed
    await peer._active_turn
    actor._rollback_attachments.assert_awaited_once()
    assert (
        len(await case.control.thread_turn_ids(user_id="owner", thread_id="thread"))
        == 1
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["postgres"], indirect=True)
@pytest.mark.parametrize("status", ["completed", "interrupted"])
async def test_steer_waiting_on_terminal_lock_cannot_admit_after_terminal(case, status):
    first = await start(case)
    task = None
    async with (
        case.memory._connection() as terminal_conn,
        case.memory._connection() as steer_conn,
    ):

        @asynccontextmanager
        async def connection():
            yield steer_conn

        memory = SimpleNamespace(_connection=connection)
        competing = PostgresChatTurnControl(
            memory=memory, event_store=ChatRunEventStore(memory=memory)
        )
        try:
            async with terminal_conn.transaction():
                await case.control._finish_on_connection(
                    terminal_conn,
                    user_id="owner",
                    thread_id="thread",
                    turn_id=first.turn.id,
                    status=status,
                    error=None,
                )
                task = asyncio.create_task(
                    competing.steer(
                        user_id="owner",
                        thread_id="thread",
                        expected_turn_id=first.turn.id,
                        client_user_message_id="too-late",
                        input_items=inputs("late"),
                    )
                )
                async with asyncio.timeout(3):
                    while not await terminal_conn.fetchval(
                        "SELECT wait_event_type='Lock' FROM pg_stat_activity "
                        "WHERE pid=$1",
                        steer_conn.get_server_pid(),
                    ):
                        await asyncio.sleep(0.01)
            with pytest.raises(ChatTurnControlError) as rejected:
                await asyncio.wait_for(task, 2)
            assert rejected.value.code == "NO_ACTIVE_TURN"
            assert (
                await terminal_conn.fetchval(
                    "SELECT count(*) FROM chat_turn_inputs "
                    "WHERE client_user_message_id='too-late'"
                )
                == 0
            )
        finally:
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["postgres"], indirect=True)
async def test_lost_commit_ack_retains_files_and_reconciles_durable_receipt(
    case, monkeypatch
):
    original_connection = case.memory._connection
    lost_ack = False

    class Connection:
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

        @asynccontextmanager
        async def transaction(self):
            nonlocal lost_ack
            async with self.conn.transaction():
                yield
            if not lost_ack:
                lost_ack = True
                raise ConnectionError("the durable COMMIT acknowledgement was lost")

    @asynccontextmanager
    async def connection():
        async with original_connection() as conn:
            yield Connection(conn)

    monkeypatch.setattr(case.memory, "_connection", connection)
    actor, op = actor_case(
        case, input_items=(*inputs(), {"type": "file", "sourceId": "attachment:new"})
    )
    actor._commit_attachments = AsyncMock(return_value=frozenset({"attachment:new"}))
    actor._rollback_attachments = AsyncMock()
    with pytest.raises(ConnectionError, match="acknowledgement was lost"):
        await actor._admit_turn_start(op)
    actor._rollback_attachments.assert_not_called()
    receipt = await actor._admit_turn_start(op)
    assert receipt.replayed
    actor._commit_attachments.assert_awaited_once()
    actor._run_turn.assert_not_called()
    assert (
        len(await case.control.thread_turn_ids(user_id="owner", thread_id="thread"))
        == 1
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("conflicting", [False, True])
async def test_legacy_duplicates_are_preserved_and_conflicts_are_explicit(
    case, conflicting
):
    first = await start(case)
    extra_input = inputs("different" if conflicting else "request")
    if case.memory is None:
        key = ("owner", "thread", first.turn.id)
        original = case.control._inputs[key][0]
        case.control._inputs[key].append(
            replace(original, ordinal=1, input=extra_input)
        )
    else:
        import json

        async with case.memory._connection() as conn:
            await conn.execute(
                """
                INSERT INTO chat_turn_inputs(user_id,session_id,turn_id,ordinal,
                    client_user_message_id,input,state,committed_at)
                SELECT user_id,session_id,turn_id,1,client_user_message_id,
                    $1::jsonb,state,committed_at FROM chat_turn_inputs
                """,
                json.dumps(extra_input),
            )
    if conflicting:
        with pytest.raises(ChatTurnControlError) as rejected:
            await start(case)
        assert rejected.value.code == "CLIENT_MESSAGE_CONFLICT"
    else:
        receipt = await start(case)
        assert receipt.replayed and receipt.turn.id == first.turn.id
    committed = await case.control.committed_inputs(
        user_id="owner", thread_id="thread", turn_id=first.turn.id
    )
    assert len(committed) == 2
    assert committed[1].input == extra_input
