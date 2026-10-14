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
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import (
    ChatProtocolRecordWrite,
    ChatTurnControlError,
    PostgresChatTurnControl,
)
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    RunCompletedEvent,
    RunInterruptedEvent,
    RunOutput,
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


async def test_legacy_history_reads_sealed_answer_and_resolved_permission(case):
    history = RuntimeStore(default_user_id="owner")
    history._connection = case.memory._connection
    pending = Interaction(
        interaction_id=case.run_id,
        session_id="thread",
        query="Import records",
        response_summary="Waiting for test balances",
        success=False,
        tool_permissions=[
            {
                "call_id": "question",
                "tool_name": "ask_user_question",
                "decision": "ask",
                "status": "pending",
                "arguments": {"question": "Which balance?"},
            }
        ],
    )
    await history._store_to_conversations(pending, user_id="owner")
    commit = final_commit(case)
    event = commit["preceding_events"][0]
    await case.control.append_protocol_records(
        user_id="owner",
        thread_id="thread",
        turn_id=case.run_id,
        records=[
            ChatProtocolRecordWrite(
                "resolved",
                0,
                "sidecar",
                {
                    "method": "vestry/toolPermission/resolved",
                    "params": {
                        "call_id": "question",
                        "decision": "allow",
                        "answers": [{"question_id": "balance", "option_id": "test"}],
                    },
                },
            ),
            ChatProtocolRecordWrite(
                "answer",
                0,
                "sidecar",
                {
                    "method": "vestry/answer/document",
                    "params": event.model_dump(mode="json"),
                },
            ),
        ],
    )
    # A draft or unsealed answer must never replace the pending history row.
    before = await history.get_interaction(
        session_id="thread",
        interaction_id=case.run_id,
        user_id="owner",
    )
    assert not before.success and before.document is None
    assert (await history.retrieve_session_preview("thread", user_id="owner"))[0][
        "preview_text"
    ] is None
    await case.control.append_protocol_records(
        user_id="owner",
        thread_id="thread",
        turn_id=case.run_id,
        records=[
            ChatProtocolRecordWrite(
                "terminal",
                0,
                "turn_completed",
                {
                    "turn": {"id": case.run_id, "status": "completed"},
                },
            )
        ],
    )
    single = await history.get_interaction(
        session_id="thread",
        interaction_id=case.run_id,
        user_id="owner",
    )
    recent = (await history.retrieve_session_history("thread", user_id="owner"))[0]
    feedback = await history.set_interaction_feedback(
        session_id="thread",
        interaction_id=case.run_id,
        actor="owner",
        user_id="owner",
        vote=1,
    )
    for result in (single, recent, feedback):
        assert result.success and result.document == event.document
        assert result.attribution == event.attribution
        assert result.tool_permissions[0]["status"] == "allowed"
        assert (
            result.tool_permissions[0]["arguments"]["answers"][0]["option_id"] == "test"
        )
    assert feedback.feedback_vote == 1
    assert await history.retrieve_session_preview("thread", user_id="owner") == [
        {"id": case.run_id, "preview_text": "Verified answer"}
    ]
    assert await history.retrieve_session_history("thread", user_id="other") == []
    assert await history.retrieve_session_preview("thread", user_id="other") == []
    with pytest.raises(KeyError):
        await history.get_interaction(
            session_id="thread",
            interaction_id=case.run_id,
            user_id="other",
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
