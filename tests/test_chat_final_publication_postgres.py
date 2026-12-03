"""Final publication versus Stop at the real PostgreSQL row-lock boundary."""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import (
    ChatTurnControlError,
    PostgresChatTurnControl,
)
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    RunCompletedEvent,
    RunInterruptedEvent,
    RunOutput,
    ToolPermissionResolvedEvent,
)
from vestry.runtime.durable_intent import IntentFrontierCheckpoint
from vestry.runtime.transcript_items import response_item_from_message

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_HISTORY_TEST_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.fixture
async def case():
    dsn = os.environ["VESTRY_HISTORY_TEST_DSN"]
    schema = "final_publication_" + uuid4().hex
    admin = await asyncpg.connect(dsn)
    await admin.execute(f"CREATE SCHEMA {schema}")
    pool = await asyncpg.create_pool(
        dsn,
        min_size=1,
        max_size=5,
        command_timeout=10,
        server_settings={"search_path": schema + ",public"},
    )
    pids: dict[str, int] = {}

    @asynccontextmanager
    async def connection():
        async with pool.acquire() as conn:
            pids[asyncio.current_task().get_name()] = conn.get_server_pid()
            yield conn

    memory = SimpleNamespace(_connection=connection)
    store = ChatRunEventStore(memory=memory)
    control = PostgresChatTurnControl(memory=memory, event_store=store)
    lease_id = str(uuid4())
    run_id = "run-" + uuid4().hex
    try:
        async with connection() as conn:
            await RuntimeStore()._create_table_if_needed(conn)
        await control.admit_start(
            checkpoint=IntentFrontierCheckpoint(
                phase="admitted",
                run_id=run_id,
                session_id="thread",
                user_id="owner",
                actor="owner",
                query="Test final publication",
                provider="test",
                provider_model="test",
                runtime_metadata={},
                frontier_index=0,
            ),
            lease_id=lease_id,
            kind="regular",
            client_user_message_id=None,
            input_items=({"type": "text", "text": "Test final publication"},),
        )
        yield SimpleNamespace(
            control=control,
            memory=memory,
            pool=pool,
            admin=admin,
            pids=pids,
            run_id=run_id,
            lease_id=lease_id,
        )
    finally:
        await pool.close()
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


def final_commit(case):
    frontier = AttributionRunSnapshot(run_id=case.run_id, session_id="thread")
    answer = AnswerAttributor.compile(raw_markdown="Verified answer", evidence=frontier)
    document, attribution = answer.document, answer.attribution
    identity = {
        "response_id": None,
        "item_id": case.run_id + ":assistant",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }
    return {
        "user_id": "owner",
        "thread_id": "thread",
        "turn_id": case.run_id,
        "intent_lease_id": case.lease_id,
        "items": [
            response_item_from_message(
                role="assistant",
                content=document.plain_text,
                run_id=case.run_id,
                **identity,
            )
        ],
        "preceding_events": [
            AnswerDocumentEvent(
                run_id=case.run_id,
                sequence=8,
                document=document,
                attribution=attribution,
                final_response_identity=identity,
            )
        ],
        "terminal": RunCompletedEvent(
            run_id=case.run_id,
            sequence=9,
            output=RunOutput(document=document, attribution=attribution),
            attribution_frontier=frontier,
            final_response_identity=identity,
        ),
    }


@pytest.mark.parametrize(
    ("next_soft_limit", "next_window"),
    [(20, 120_000), (80_000, 800)],
    ids=["new-history-reaches-soft-limit", "total-reaches-hard-limit"],
)
async def test_followups_reuse_committed_compaction_in_the_same_thread(
    case, next_soft_limit, next_window
):
    from tests.test_synthesis_context_compaction import _context, _empty_snapshot
    from vestry.runtime.chat_protocol import ChatProtocolProjector
    from vestry.runtime.durable_intent import DurableIntentCheckpointStore
    from vestry.runtime.loop.compaction import SUMMARY_PREFIX
    from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.transcript_items import ContextCheckpointItem

    control = case.control
    scope = {"user_id": "owner", "thread_id": "thread"}
    model = {"provider": "xai", "model": "grok-test"}
    projector = ChatProtocolProjector(control)
    store = ChatRunEventStore(memory=case.memory)
    summary = response_item_from_message(
        role="user",
        content=SUMMARY_PREFIX + "\n" + "Retained summary. " * 200,
        run_id=case.run_id,
    )
    checkpoint = ContextCheckpointItem(
        message=summary.content,
        replacement_history=[summary],
        original_item_count=50,
        reason="token_budget",
        trigger="auto",
        created_for_run_id=case.run_id,
    )
    await control.append_context_window_exceeded(**scope, turn_id=case.run_id, **model)
    for _ in range(2):
        await store.append_context_checkpoint(
            user_id="owner",
            session_id="thread",
            run_id=case.run_id,
            checkpoint=checkpoint,
        )
    service = AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        memory_service=case.memory,
        system_prompt_builder=lambda **_: "System",
    )

    async def prepare(transcript, query, *, soft_limit=600, window=120_000):
        context = _context(
            context_window=window,
            auto_compact_token_limit=soft_limit,
            query=query,
            run_id=case.run_id,
            session_id="thread",
            actor="owner",
        )
        prepared, model_input = await service._prepare_transcript_input(
            context=context,
            transcript_store=transcript,
            session_id="thread",
            system_prompt="System",
            attribution_snapshot=AttributionRunSnapshot(
                run_id=case.run_id, session_id="thread"
            ),
            tool_snapshot_id=_empty_snapshot().snapshot_id,
        )
        return prepared, model_input, context.provider.client.requests

    query = "Test final publication"
    for i in range(3):
        commit = final_commit(case)
        commit["items"].insert(
            0,
            response_item_from_message(
                role="user",
                content=query,
                run_id=case.run_id,
            ),
        )
        records = await control.commit_terminal(**commit)
        await projector.project_batch(records, **scope)
        await DurableIntentCheckpointStore(memory=case.memory).complete(
            user_id="owner",
            session_id="thread",
            run_id=case.run_id,
            lease_id=case.lease_id,
        )
        case.run_id = "followup-" + uuid4().hex
        case.lease_id = str(uuid4())
        query = f"Next question {i}"
        await control.admit_start(
            checkpoint=IntentFrontierCheckpoint(
                phase="admitted",
                run_id=case.run_id,
                session_id="thread",
                user_id="owner",
                actor="owner",
                query=query,
                provider=model["provider"],
                provider_model=model["model"],
                runtime_metadata={},
                frontier_index=0,
            ),
            lease_id=case.lease_id,
            kind="regular",
            client_user_message_id=None,
            input_items=({"type": "text", "text": query},),
        )
        transcript = await CanonicalChatTranscriptStore.from_turn_control(
            control,
            "thread",
            user_id="owner",
            exclude_run_id=case.run_id,
        )
        assert transcript.latest_context_checkpoint() == checkpoint
        assert not transcript.context_window_exceeded(**model)
        messages = [item.get("content") for item in transcript.history_messages()]
        assert messages.count(summary.content) == 1
        assert messages.count("Verified answer") == i + 1

        prepared, model_input, requests = await prepare(transcript, query)
        assert prepared is transcript
        assert not requests
        assert model_input[-1]["content"] == query
        assert sum(item.get("content") == summary.content for item in model_input) == 1

    renewed, _, requests = await prepare(
        transcript, query, soft_limit=next_soft_limit, window=next_window
    )
    assert len(requests) == 1
    updated = renewed.latest_context_checkpoint()
    assert updated.created_for_run_id == case.run_id
    assert updated.capsule.input_tokens_after < next_window


async def test_rejected_checkpoint_projection_rolls_back_the_journal(case):
    from vestry.runtime.transcript_items import ContextCheckpointItem

    store = ChatRunEventStore(memory=case.memory)
    missing_run = "unadmitted-" + uuid4().hex
    checkpoint = ContextCheckpointItem(
        message="Summary",
        replacement_history=[
            response_item_from_message(role="user", content="Summary")
        ],
        original_item_count=1,
        reason="token_budget",
        trigger="auto",
        created_for_run_id=missing_run,
    )
    with pytest.raises(ChatTurnControlError, match="turn does not exist"):
        await store.append_context_checkpoint(
            user_id="owner",
            session_id="thread",
            run_id=missing_run,
            checkpoint=checkpoint,
        )
    async with case.pool.acquire() as conn:
        assert not await conn.fetchval(
            "SELECT EXISTS(SELECT 1 FROM chat_run_events WHERE run_id = $1)",
            missing_run,
        )
        assert not await conn.fetchval(
            "SELECT EXISTS(SELECT 1 FROM chat_protocol_records WHERE turn_id = $1)",
            missing_run,
        )


async def test_recovery_reads_only_the_requested_turn_and_permission(case):
    store = ChatRunEventStore(memory=case.memory)
    scope = {"user_id": "owner", "session_id": "thread", "run_id": case.run_id}
    await store.append_batch(
        **scope,
        events=[
            ToolPermissionResolvedEvent(
                run_id=case.run_id,
                sequence=0,
                call_id="call-1",
                tool_name="remember",
                decision="allow",
            )
        ],
    )
    assert await store.has_permission_resolution(**scope, call_id="call-1")
    for field in ("user_id", "session_id", "run_id", "call_id"):
        other = {**scope, "call_id": "call-1", field: "other"}
        assert not await store.has_permission_resolution(**other)
    assert await store.terminal_event_name(run_id=case.run_id, user_id="owner") is None
    await case.control.commit_terminal(**final_commit(case))
    assert (
        await store.terminal_event_name(run_id=case.run_id, user_id="owner")
        == "run_completed"
    )
    assert await store.terminal_event_name(run_id=case.run_id, user_id="other") is None


async def wait_for_row_lock(case, task):
    """Observe server lock contention instead of relying on task sleep order."""
    async with asyncio.timeout(5):
        while True:
            if task.done():
                await task
                pytest.fail("Operation completed before reaching the held turn row")
            pid = case.pids.get(task.get_name())
            if pid is not None:
                blocked = await case.admin.fetchval(
                    "SELECT cardinality(pg_blocking_pids($1)) > 0", pid
                )
                if blocked:
                    return
            await asyncio.sleep(0.005)


async def durable_state(case):
    async with case.memory._connection() as conn:
        rows = await conn.fetch(
            "SELECT item_kind,event,xmin::text AS transaction_id "
            "FROM chat_run_events WHERE run_id=$1 ORDER BY global_seq",
            case.run_id,
        )
        turn = await conn.fetchrow(
            "SELECT status,interrupt_requested_at,xmin::text AS transaction_id "
            "FROM chat_turns WHERE turn_id=$1",
            case.run_id,
        )
        state = await conn.fetchrow(
            "SELECT active_turn_id,xmin::text AS transaction_id "
            "FROM chat_session_turn_state WHERE user_id='owner' AND session_id='thread'"
        )
    return (
        [{**dict(row), "event": json.loads(row["event"])} for row in rows],
        turn,
        state,
    )


@pytest.mark.parametrize("first", ["interrupt", "seal"])
async def test_publication_and_interrupt_share_one_durable_boundary(case, first):
    commit = final_commit(case)

    async def interrupt():
        return await case.control.request_interrupt(
            user_id="owner", thread_id="thread", turn_id=case.run_id
        )

    operations = {
        "interrupt": interrupt,
        "seal": lambda: case.control.commit_terminal(**commit),
    }
    tasks = {}
    try:
        async with case.pool.acquire() as blocker, blocker.transaction():
            await blocker.fetchrow(
                "SELECT * FROM chat_turns WHERE turn_id=$1 FOR UPDATE", case.run_id
            )
            # Queue the two real operations behind a held row lock in a known
            # order. The seal has already staged journal writes when it waits.
            for name in (first, "seal" if first == "interrupt" else "interrupt"):
                tasks[name] = asyncio.create_task(operations[name](), name=name)
                await wait_for_row_lock(case, tasks[name])
            rows, turn, state = await durable_state(case)
            assert rows == []
            assert turn["status"] == "inProgress"
            assert state["active_turn_id"] == case.run_id

        if first == "interrupt":
            stopped = await tasks["interrupt"]
            assert stopped.interrupt_requested
            with pytest.raises(ChatTurnControlError) as failure:
                await tasks["seal"]
            assert failure.value.code == "TURN_INTERRUPTED"
            rows, turn, state = await durable_state(case)
            # The provisional response item, frontier, final document and
            # completed event all rolled back; the accepted Stop survived.
            assert rows == []
            assert turn["status"] == "inProgress"
            assert turn["interrupt_requested_at"] is not None
            assert state["active_turn_id"] == case.run_id
            await case.control.commit_terminal(
                user_id="owner",
                thread_id="thread",
                turn_id=case.run_id,
                intent_lease_id=case.lease_id,
                items=[],
                terminal=RunInterruptedEvent(run_id=case.run_id, sequence=9),
            )
            rows, turn, state = await durable_state(case)
            assert [row["event"]["event"] for row in rows] == ["run_interrupted"]
            assert turn["status"] == "interrupted"
        else:
            records = await tasks["seal"]
            # This Stop's SELECT started while the turn was active. After
            # waiting, it must read the updated status, not latch a stale row.
            assert await tasks["interrupt"] is None
            rows, turn, state = await durable_state(case)
            assert len(records) == len(rows) == 4
            assert [row["item_kind"] for row in rows] == [
                "response_item",
                "attribution_frontier",
                "emitted_event",
                "emitted_event",
            ]
            assert rows[0]["event"]["phase"] == "final_answer"
            assert rows[0]["event"]["content"] == "Verified answer"
            assert rows[2]["event"]["event"] == "answer_document"
            assert rows[3]["event"]["event"] == "run_completed"
            assert {
                key: rows[0]["event"].get(key)
                for key in (
                    "item_id",
                    "response_id",
                    "output_index",
                    "provider_turn",
                    "phase",
                )
            } == rows[2]["event"]["final_response_identity"]
            assert turn["status"] == "completed"
            assert turn["interrupt_requested_at"] is None
            assert await case.control.commit_terminal(**commit) == []

        assert state["active_turn_id"] is None
        assert {row["transaction_id"] for row in rows} == {
            turn["transaction_id"],
            state["transaction_id"],
        }
        assert await interrupt() is None
    finally:
        for task in tasks.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)


@pytest.mark.asyncio
async def test_steer_before_terminal_rolls_back_answer_then_continues(case):
    from vestry.runtime.chat_turn_control import ChatTurnNeedsContinuation

    await case.control.steer(
        user_id="owner",
        thread_id="thread",
        expected_turn_id=case.run_id,
        client_user_message_id="late-input",
        input_items=({"type": "text", "text": "include late amendment"},),
    )
    with pytest.raises(ChatTurnNeedsContinuation):
        await case.control.commit_terminal(**final_commit(case))
    turn = await case.control.get_turn(
        user_id="owner", thread_id="thread", turn_id=case.run_id
    )
    assert turn.status == "inProgress"
    assert (
        await case.pool.fetchval(
            "SELECT count(*) FROM chat_run_events "
            "WHERE run_id=$1 AND event->>'event'='run_completed'",
            case.run_id,
        )
        == 0
    )
    drain = await case.control.drain_pending_inputs(
        user_id="owner", thread_id="thread", turn_id=case.run_id
    )
    assert [item.client_user_message_id for item in drain.inputs] == ["late-input"]
    await case.control.commit_terminal(**final_commit(case))
    turn = await case.control.get_turn(
        user_id="owner", thread_id="thread", turn_id=case.run_id
    )
    assert turn.status == "completed"


@pytest.mark.asyncio
async def test_failed_terminal_records_accepted_input_once(case):
    from vestry.runtime.contracts import RunError, RunFailedEvent

    await case.control.steer(
        user_id="owner",
        thread_id="thread",
        expected_turn_id=case.run_id,
        client_user_message_id="accepted-input",
        input_items=({"type": "text", "text": "preserve this input"},),
    )
    terminal = RunFailedEvent(
        run_id=case.run_id,
        sequence=9,
        error=RunError(code="PROVIDER_ERROR", message="connection interrupted"),
    )
    for _ in range(2):
        await case.control.commit_terminal(
            user_id="owner",
            thread_id="thread",
            turn_id=case.run_id,
            intent_lease_id=case.lease_id,
            items=(),
            terminal=terminal,
        )
    committed = await case.control.committed_inputs(
        user_id="owner", thread_id="thread", turn_id=case.run_id
    )
    assert (
        sum(item.client_user_message_id == "accepted-input" for item in committed) == 1
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["interrupted", "failed"])
async def test_terminal_keeps_consumed_input_and_resolves_pending_by_outcome(
    case, status
):
    from vestry.runtime.contracts import RunError, RunFailedEvent

    async def steer(identity):
        await case.control.steer(
            user_id="owner",
            thread_id="thread",
            expected_turn_id=case.run_id,
            client_user_message_id=identity,
            input_items=({"type": "text", "text": identity},),
        )

    await steer("consumed")
    await case.control.drain_pending_inputs(
        user_id="owner", thread_id="thread", turn_id=case.run_id
    )
    await steer("not-consumed")
    terminal = (
        RunInterruptedEvent(run_id=case.run_id, sequence=0)
        if status == "interrupted"
        else RunFailedEvent(
            run_id=case.run_id,
            sequence=0,
            error=RunError(code="TEST", message="test failure"),
        )
    )
    records = await case.control.commit_terminal(
        user_id="owner",
        thread_id="thread",
        turn_id=case.run_id,
        items=(),
        terminal=terminal,
        intent_lease_id=case.lease_id,
    )
    async with case.pool.acquire() as conn:
        states = await conn.fetch(
            "SELECT client_user_message_id, state FROM chat_turn_inputs "
            "WHERE turn_id=$1 ORDER BY ordinal",
            case.run_id,
        )
        assert [r["state"] for r in states] == ["committed"] * (
            2 if status == "interrupted" else 3
        )
        stored = await conn.fetchval(
            "SELECT status FROM chat_turns WHERE turn_id=$1", case.run_id
        )
        assert stored == status
    pending_receipt = await case.control.input_admission(
        user_id="owner",
        thread_id="thread",
        client_user_message_id="not-consumed",
        input_items=({"type": "text", "text": "not-consumed"},),
    )
    assert (pending_receipt is None) == (status == "interrupted")
    # Failed pending input is recorded exactly once, without inventing execution.
    serialized = [r.event for r in records if r.item_kind == "response_item"]
    assert sum("not-consumed" in str(item) for item in serialized) == (
        status == "failed"
    )
    assert not any("function_call" in str(item) for item in serialized)
