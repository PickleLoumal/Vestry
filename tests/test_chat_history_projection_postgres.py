"""History checkpoint parity through the production schema and SQL adapter."""

import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_history_projection import (
    history_record_pages,
    materialize_turn_history,
)
from vestry.runtime.chat_turn_control import (
    ChatProtocolRecordWrite,
    PostgresChatTurnControl,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_HISTORY_TEST_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.fixture
async def case():
    dsn = os.environ["VESTRY_HISTORY_TEST_DSN"]
    schema = "history_" + uuid4().hex
    admin = await asyncpg.connect(dsn)
    await admin.execute(f"CREATE SCHEMA {schema}")
    pool = await asyncpg.create_pool(
        dsn, min_size=1, max_size=4, server_settings={"search_path": schema + ",public"}
    )

    @asynccontextmanager
    async def connection():
        async with pool.acquire() as conn:
            yield conn

    memory = SimpleNamespace(_connection=connection)
    async with connection() as conn:
        await RuntimeStore()._create_table_if_needed(conn)
        await conn.execute("""INSERT INTO chat_turns(
            user_id,session_id,turn_id,ordinal,kind,status,completed_at)
            VALUES ('owner','thread','turn',0,'regular','completed',now()),
                   ('other','thread','turn',0,'regular','completed',now())""")
    control = PostgresChatTurnControl(memory=memory, event_store=None)
    try:
        yield control, memory
    finally:
        await pool.close()
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


def records(delta_count=600):
    result = [
        ChatProtocolRecordWrite(
            "start",
            0,
            "item_started",
            {
                "item": {
                    "id": "answer",
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": "",
                }
            },
        )
    ]
    result += [
        ChatProtocolRecordWrite(
            f"delta-{i}",
            0,
            "item_delta",
            {"method": "item/agentMessage/delta", "itemId": "answer", "delta": "x"},
        )
        for i in range(delta_count)
    ]
    result += [
        ChatProtocolRecordWrite(
            "complete",
            0,
            "item_completed",
            {
                "item": {
                    "id": "answer",
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": "x" * delta_count,
                }
            },
        ),
        ChatProtocolRecordWrite(
            "terminal",
            0,
            "turn_completed",
            {"turn": {"id": "turn", "status": "completed"}},
        ),
    ]
    return result


async def read(memory, **kwargs):
    return [
        r
        async for page in history_record_pages(memory, "owner", "thread", **kwargs)
        for r in page
    ]


async def test_legacy_windows_bind_only_owned_displayable_terminal_parts(case):
    control, memory = case
    writes = []
    async with memory._connection() as conn:
        for provider_turn, window in enumerate(
            (
                "openai",
                "deepseek",
                "filtered",
                "wrong-id",
                "wrong-response",
                "wrong-turn",
                "not-complete",
                "other-provider",
                "modern-empty",
                "private",
            )
        ):
            receipt = {
                "event": "reasoning_window_completed",
                "window_id": window,
                "provider_response_id": window,
                "provider_turn": provider_turn,
                "status": "completed",
                "text": "untyped",
            }
            if window == "filtered":
                receipt["finish_reason"] = "content_filter"
            if window == "modern-empty":
                receipt["summary_parts"] = []
            source = await conn.fetchval(
                """INSERT INTO chat_run_events (user_id,session_id,run_id,seq,event)
                   VALUES ('owner','thread','turn',$1,$2::jsonb)
                   RETURNING global_seq""",
                provider_turn,
                json.dumps(receipt),
            )
            seal = ChatProtocolRecordWrite(
                f"seal-{window}",
                source,
                "item_completed",
                {
                    "item": {
                        "type": "reasoning",
                        "id": window,
                        "summary": [],
                        "content": ["untyped"],
                    }
                },
            )
            writes.append(seal)
            provider = {
                "openai": "chatgpt",
                "private": "openai",
                "other-provider": "opaque",
            }.get(window, "deepseek")
            for position in (1, 0) if window == "openai" else (0,):
                native_id = f"{window}-{position}"
                native_item = {
                    "type": "reasoning",
                    "id": native_id,
                    "status": "in_progress"
                    if window == "not-complete"
                    else "completed",
                    "content": [{"type": "reasoning_text", "text": "DS visible"}],
                    "summary": [
                        {"type": "summary_text", "text": f" OA {position}\n"},
                        {"type": "reasoning_text", "text": "never visible"},
                    ]
                    if window != "private"
                    else [],
                }
                marker = {
                    "type": "reasoning",
                    "run_id": "turn",
                    "native_provider": provider,
                    "provider_item": native_item,
                    "item_id": "different" if window == "wrong-id" else native_id,
                    "response_id": "different"
                    if window == "wrong-response"
                    else window,
                    "provider_turn": -1 if window == "wrong-turn" else provider_turn,
                    "output_index": position,
                }
                writes.append(
                    ChatProtocolRecordWrite(
                        f"native-{native_id}",
                        0,
                        "context_marker",
                        {"markerKind": "response_item", "item": marker},
                        context_only=True,
                    )
                )

    writes.append(
        ChatProtocolRecordWrite(
            "terminal",
            0,
            "turn_completed",
            {"turn": {"id": "turn", "status": "completed"}},
        )
    )
    await control.append_protocol_records(
        user_id="owner", thread_id="thread", turn_id="turn", records=writes
    )
    # Even an identical turn/window ID from a different actor cannot see the value.
    await control.append_protocol_records(
        user_id="other", thread_id="thread", turn_id="turn", records=writes
    )
    async with memory._connection() as conn:
        await conn.execute("UPDATE chat_turn_history SET projector_version=2")

    def summaries(records):
        return {
            r.payload["item"]["id"]: r.payload["item"]["summary"]
            for r in records
            if r.record_kind == "item_completed" and r.payload["item"]["summary"]
        }

    expected = {"openai": [" OA 0\n", " OA 1\n"], "deepseek": ["DS visible"]}
    assert summaries(await read(memory, page_size=3)) == expected
    assert (
        summaries(
            await control.protocol_records(
                user_id="owner",
                thread_id="thread",
                turn_ids=("turn",),
                include_context=False,
            )
        )
        == expected
    )
    assert (
        summaries(
            await control.protocol_records(
                user_id="other",
                thread_id="thread",
                turn_ids=("turn",),
                include_context=False,
            )
        )
        == {}
    )
    async with memory._connection() as conn:
        version = await conn.fetchval(
            "SELECT max(projector_version) FROM chat_turn_history"
        )
        rewritten = await conn.fetchval(
            """SELECT count(*) FROM chat_protocol_records
               WHERE record_kind='item_completed'
                 AND payload#>'{item,summary}' != '[]'::jsonb"""
        )
        assert version == 2
        assert rewritten == 0


async def test_inherited_answer_scope_is_owned_snapshot_not_source_lookup(case):
    from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
    from vestry.runtime.chat_protocol import protocol_record_notification
    from vestry.runtime.chat_turn_control import ChatTurnControlError

    control, memory = case

    @asynccontextmanager
    async def transaction_connection(**kwargs):
        async with memory._connection() as conn, conn.transaction(**kwargs):
            yield conn

    memory._transaction_connection = transaction_connection
    document = AnswerDocument.create(
        document_id="answer", revision=1, visibility="user", blocks=(), plain_text="answer"
    )
    graph = AttributionGraphSnapshot.create(
        graph_id="graph", run_id="turn", session_id="thread", document_id="answer", revision=1
    )
    payload = {
        "run_id": "turn", "document": document.model_dump(mode="json"),
        "attribution": graph.model_dump(mode="json"),
    }
    async with memory._connection() as conn:
        await conn.execute("INSERT INTO rag_session_meta (user_id,session_id,title) VALUES ('owner','thread','source')")
    original = await control.append_protocol_records(
        user_id="owner", thread_id="thread", turn_id="turn",
        records=[ChatProtocolRecordWrite("legacy-answer", 1, "sidecar", {
            "method": "vestry/answer/document", "params": payload,
            # Delivery cannot be overridden by data in a persisted event.
            "scope": {"threadId": "unrelated", "turnId": "unrelated"},
        })],
    )
    for parent, child in (("thread", "fork"), ("fork", "nested")):
        await control.fork_thread(
            user_id="owner", source_thread_id=parent, new_thread_id=child,
            metadata={}, last_turn_id=None, before_turn_id=None,
        )
        inherited = await control.protocol_records(user_id="owner", thread_id=child)
        assert len(inherited) == 1
        assert inherited[0].payload == original[0].payload
        wire = protocol_record_notification(inherited[0])
        assert wire["scope"] == {"threadId": child, "turnId": "turn"}
        assert wire["params"] == payload
        assert not await control.protocol_records(user_id="other", thread_id=child)
    with pytest.raises(ChatTurnControlError, match="no rollout"):
        await control.fork_thread(
            user_id="other", source_thread_id="fork", new_thread_id="stolen",
            metadata={}, last_turn_id=None, before_turn_id=None,
        )
    # A failed transaction cannot install a partially copied fork.
    async with memory._connection() as conn:
        await conn.execute("INSERT INTO chat_thread_metadata(user_id,thread_id,metadata) VALUES ('owner','collision','{}')")
    with pytest.raises(asyncpg.UniqueViolationError):
        await control.fork_thread(
            user_id="owner", source_thread_id="fork", new_thread_id="collision",
            metadata={}, last_turn_id=None, before_turn_id=None,
        )
    async with memory._connection() as conn:
        assert not await conn.fetchval("SELECT EXISTS(SELECT 1 FROM chat_thread_forks WHERE thread_id='collision')")
        # Snapshots remain independent after an ancestor is removed.
        await conn.execute("DELETE FROM chat_protocol_thread_state WHERE thread_id IN ('thread','fork')")
        await conn.execute("DELETE FROM chat_turns WHERE session_id IN ('thread','fork')")
        await conn.execute("DELETE FROM chat_thread_forks WHERE thread_id='fork'")
    inherited = await control.protocol_records(user_id="owner", thread_id="nested")
    assert protocol_record_notification(inherited[0])["params"]["attribution"] == payload["attribution"]


async def test_stream_size_does_not_multiply_rows_in_either_chat_journal(case):
    from tests.test_session_actor_rollout_items import _FakeCoordinator
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.contracts import (
        AssistantMessageDeltaEvent,
        AssistantMessageEvent,
        AssistantMessageStartedEvent,
        ReasoningDeltaEvent,
        ReasoningWindowCompletedEvent,
        ReasoningWindowStartedEvent,
    )
    from vestry.runtime.session_actor import SessionActor

    control, memory = case
    async with memory._connection() as conn:
        await conn.execute(
            "UPDATE chat_turns SET status='inProgress', completed_at=NULL "
            "WHERE user_id='owner' AND session_id='thread' AND turn_id='turn'"
        )
    actor = SessionActor(
        "thread",
        owner_user_id="owner",
        coordinator=_FakeCoordinator(),
        event_store=ChatRunEventStore(memory=memory),
    )
    message = dict(run_id="turn", item_id="message", phase="commentary", output_index=0)
    reasoning = dict(run_id="turn", window_id="window", provider_turn=0)
    try:
        await actor._enqueue_event(ReasoningWindowStartedEvent(sequence=0, **reasoning))
        await actor._enqueue_event(AssistantMessageStartedEvent(sequence=1, **message))
        for index in range(1000):
            await actor._enqueue_event(
                ReasoningDeltaEvent(
                    sequence=2 + 2 * index,
                    chunk_seq=index,
                    summary_index=0,
                    delta="算",
                    **reasoning,
                )
            )
            await actor._enqueue_event(
                AssistantMessageDeltaEvent(
                    sequence=3 + 2 * index,
                    delta="📊",
                    **message,
                )
            )
        await actor._enqueue_event(
            ReasoningWindowCompletedEvent(
                sequence=2002,
                duration_ms=10,
                status="completed",
                **reasoning,
            )
        )
        await actor._enqueue_event(
            AssistantMessageEvent(
                sequence=2003,
                text="📊" * 1000,
                **message,
            )
        )
    finally:
        await actor.close()

    async with memory._connection() as conn:
        raw_events = await conn.fetch(
            "SELECT event->>'event' AS name FROM chat_run_events WHERE user_id='owner' "
            "AND session_id='thread' AND run_id='turn' ORDER BY global_seq"
        )
    assert [r["name"] for r in raw_events] == [
        "reasoning_window_started",
        "assistant_message_started",
        "reasoning_window_completed",
        "assistant_message",
    ]
    saved = await control.protocol_records(user_id="owner", thread_id="thread")
    assert [r.record_kind for r in saved] == [
        "item_started",
        "item_started",
        "item_completed",
        "item_completed",
    ]
    assert saved[2].payload["item"]["summary"] == ["算" * 1000]
    assert saved[3].payload["item"]["text"] == "📊" * 1000


async def test_checkpoint_atomic_append_cold_warm_late_tail_and_restart(case):
    control, memory = case
    raw = await control.append_protocol_records(
        user_id="owner", thread_id="thread", turn_id="turn", records=records()
    )
    cold = await read(memory, page_size=2)
    assert [r.sequence for r in cold] == [1, 602, 603]
    assert await read(memory, after_sequence=1, page_size=73) == list(raw[1:])
    # Another adapter reads the same durable checkpoint after restart.
    restarted = PostgresChatTurnControl(memory=memory, event_store=None)
    assert [
        r
        async for page in restarted.history_record_pages(
            user_id="owner", thread_id="thread"
        )
        for r in page
    ] == cold
    late = await control.append_protocol_records(
        user_id="owner",
        thread_id="thread",
        turn_id="turn",
        records=[
            ChatProtocolRecordWrite(
                "late",
                0,
                "item_delta",
                {
                    "itemId": "answer",
                    "method": "item/agentMessage/delta",
                    "delta": " late",
                },
            )
        ],
    )
    assert await read(memory) == cold + list(late)
    assert [
        r
        async for page in control.history_record_pages(
            user_id="other", thread_id="thread"
        )
        for r in page
    ] == []
    async with memory._connection() as conn:
        assert (
            await conn.fetchval(
                "SELECT through_sequence FROM chat_turn_history WHERE user_id=$1",
                "owner",
            )
            == 603
        )
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM chat_protocol_records WHERE user_id=$1", "owner"
            )
            == 604
        )


async def test_backfill_version_rollback_and_cascade(case):
    control, memory = case
    await control.append_protocol_records(
        user_id="owner", thread_id="thread", turn_id="turn", records=records(5)
    )
    async with memory._connection() as conn:
        await conn.execute("DELETE FROM chat_turn_history")
        with pytest.raises(RuntimeError):
            async with conn.transaction():
                await materialize_turn_history(conn, "owner", "thread", "turn")
                raise RuntimeError("rollback")
        assert await conn.fetchval("SELECT count(*) FROM chat_turn_history") == 0
    assert [r.sequence for r in await read(memory)] == [1, 7, 8]
    async with memory._connection() as conn:
        await conn.execute(
            "UPDATE chat_turn_history SET projector_version=0, "
            "replay_sequences=ARRAY[1]::bigint[]"
        )
    assert [r.sequence for r in await read(memory)] == [1, 7, 8]
    async with memory._connection() as conn:
        await conn.execute("DELETE FROM chat_turns WHERE user_id='owner'")
        assert await conn.fetchval("SELECT count(*) FROM chat_turn_history") == 0
    assert await read(memory) == []


async def test_read_boundary_excludes_concurrent_append_and_keeps_unfinished_deltas(
    case,
):
    control, memory = case
    await control.append_protocol_records(
        user_id="owner", thread_id="thread", turn_id="turn", records=records(4)[:-2]
    )
    pages = history_record_pages(memory, "owner", "thread", page_size=2)
    first = await anext(pages)
    appended = await control.append_protocol_records(
        user_id="owner", thread_id="thread", turn_id="turn", records=records(4)[-2:]
    )
    snapshot = list(first) + [r async for page in pages for r in page]
    assert [r.sequence for r in snapshot] == [1, 2, 3, 4, 5]
    assert await read(memory, after_sequence=5) == list(appended)


async def test_batch_proposals_use_three_queries_and_match_individual_documents(
    case, monkeypatch
):
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vestry.application.services.proposal_models import (
        build_proposal_group_document,
    )
    from vestry.ledger.models import (
        ProposalGroupORM,
        ProposalItemORM,
        ProposalRevisionORM,
    )
    from vestry.ledger.repositories import proposal_store

    _, memory = case
    async with memory._connection() as conn:
        schema = await conn.fetchval("SELECT current_schema()")
    engine = create_async_engine(
        os.environ["VESTRY_HISTORY_TEST_DSN"].replace(
            "postgresql://", "postgresql+asyncpg://"
        ),
        connect_args={"server_settings": {"search_path": schema + ",public"}},
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def session_scope():
        async with sessions() as session, session.begin():
            yield session

    monkeypatch.setattr(proposal_store, "session_scope", session_scope)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda c: ProposalGroupORM.metadata.create_all(
                    c,
                    tables=[
                        ProposalGroupORM.__table__,
                        ProposalItemORM.__table__,
                        ProposalRevisionORM.__table__,
                    ],
                )
            )
        store = proposal_store.PostgresProposalStore()
        documents = [
            build_proposal_group_document(
                session_id="thread",
                actor=owner,
                title="History proposal",
                summary="",
                entries=[
                    {
                        "action_type": "create_transaction",
                        "payload": {},
                        "summary": str(index),
                    }
                    for index in range(3)
                ],
            )
            for owner in ["owner", "owner", "other"]
        ]
        for doc in documents:
            await store.save_group(doc.model_dump(mode="python"))
        expected = {
            doc.group_id: await store.get_group(doc.group_id, actor="owner")
            for doc in documents[:2]
        }
        queries = []
        event.listen(
            engine.sync_engine,
            "before_cursor_execute",
            lambda *args: queries.append(args[2]),
        )
        actual = await store.get_groups(
            [doc.group_id for doc in reversed(documents)]
            + [documents[0].group_id, "missing"],
            actor="owner",
        )
        assert actual == expected
        assert len(queries) == 3
    finally:
        await engine.dispose()


async def test_cloud_migration_targets_memory_schema(case):
    from pathlib import Path

    _, memory = case
    async with memory._connection() as conn:
        schema = await conn.fetchval("SELECT current_schema()")
        await conn.execute("CREATE SCHEMA IF NOT EXISTS memory")
        try:
            await conn.execute(
                "CREATE TABLE memory.chat_turns "
                f"(LIKE {schema}.chat_turns INCLUDING ALL)"
            )
            await conn.execute("""CREATE FUNCTION memory.current_memory_user_id()
                RETURNS text LANGUAGE sql STABLE AS $$
                SELECT nullif(current_setting('app.current_user_id',true),'') $$""")
            await conn.execute("SET search_path=public")
            await conn.execute(
                Path(
                    "supabase/migrations/20261013010000_chat_history_projection.sql"
                ).read_text()
            )
            assert await conn.fetchval("SELECT current_schema()") == "memory"
            assert await conn.fetchval(
                "SELECT relrowsecurity FROM pg_class "
                "WHERE oid='memory.chat_turn_history'::regclass"
            )
            assert await conn.fetchval(
                "SELECT confrelid='memory.chat_turns'::regclass FROM pg_constraint "
                "WHERE conrelid='memory.chat_turn_history'::regclass AND contype='f'"
            )
            assert (
                await conn.fetchval(
                    "SELECT count(*) FROM pg_policies WHERE schemaname='memory' "
                    "AND tablename='chat_turn_history'"
                )
                == 1
            )
        finally:
            await conn.execute("DROP SCHEMA memory CASCADE")
            await conn.execute(f"SET search_path={schema},public")


async def test_representative_cold_history_measurement(case):
    import json
    import statistics
    import time
    from dataclasses import replace
    from pathlib import Path

    from vestry.runtime.chat_protocol import compact_protocol_records

    control, memory = case
    for index in range(12):
        turn_id = "turn" if index == 0 else f"turn-{index}"
        if index:
            async with memory._connection() as conn:
                await conn.execute(
                    """INSERT INTO chat_turns(
                    user_id,session_id,turn_id,ordinal,kind,status,completed_at)
                    VALUES ('owner','thread',$1,$2,'regular','completed',now())""",
                    turn_id,
                    index,
                )
        writes = [
            replace(record, source_key=f"{turn_id}:{record.source_key}")
            for record in records()
        ]
        writes[-1] = replace(
            writes[-1], payload={"turn": {"id": turn_id, "status": "completed"}}
        )
        await control.append_protocol_records(
            user_id="owner", thread_id="thread", turn_id=turn_id, records=writes
        )
    before, after = [], []
    for _ in range(5):
        start = time.perf_counter()
        raw = await control.protocol_records(
            user_id="owner", thread_id="thread", include_context=False
        )
        expected = compact_protocol_records(raw)
        before.append((time.perf_counter() - start) * 1000)
        start = time.perf_counter()
        actual = await read(memory)
        after.append((time.perf_counter() - start) * 1000)
        assert actual == list(expected)
    result = {
        "scenario": "12 completed turns, 600 deltas per answer, isolated PostgreSQL 16",
        "raw_payload_rows": len(raw),
        "projected_payload_rows": len(actual),
        "before_ms": before,
        "after_ms": after,
        "before_median_ms": statistics.median(before),
        "after_median_ms": statistics.median(after),
        "parity": True,
    }
    output = os.getenv("VESTRY_HISTORY_BENCHMARK_OUTPUT")
    if output:
        Path(output).write_text(json.dumps(result, indent=2) + "\n")


@pytest.mark.parametrize("terminal_status", ["completed", "interrupted", "failed"])
async def test_bootstrap_snapshot_uses_canonical_lifecycle_not_raw_terminal(
    case, terminal_status
):
    control, memory = case
    # Fixture's raw row is already completed: canonical start has not caught up
    # with that commit. This is precisely the raw commit -> projection window.
    await control.append_protocol_records(
        user_id="owner",
        thread_id="thread",
        turn_id="turn",
        records=[
            ChatProtocolRecordWrite(
                "turn-start",
                0,
                "turn_started",
                {"turn": {"id": "turn", "status": "inProgress"}},
            )
        ],
    )
    snapshot = await control.replay_snapshot(user_id="owner", thread_id="thread")
    assert snapshot.through_sequence == 1
    assert snapshot.active_turn_id == "turn"
    assert snapshot.visible_turn_ids == ("turn",)
    for after in (0, 1):
        assert [
            r.sequence
            for r in await read(
                memory, after_sequence=after, through_sequence=snapshot.through_sequence
            )
        ] == ([1] if after == 0 else [])
    # Both the terminal and next admission are published before we read pages.
    await control.append_protocol_records(
        user_id="owner",
        thread_id="thread",
        turn_id="turn",
        records=[
            ChatProtocolRecordWrite(
                "turn-terminal",
                0,
                "turn_completed",
                {"turn": {"id": "turn", "status": terminal_status}},
            )
        ],
    )
    finished = await control.replay_snapshot(user_id="owner", thread_id="thread")
    assert finished.active_turn_id is None
    async with memory._connection() as conn:
        await conn.execute("""INSERT INTO chat_turns(
            user_id,session_id,turn_id,ordinal,kind,status)
            VALUES ('owner','thread','next',1,'regular','inProgress')""")
    await control.append_protocol_records(
        user_id="owner",
        thread_id="thread",
        turn_id="next",
        records=[
            ChatProtocolRecordWrite(
                "next-start",
                0,
                "turn_started",
                {"turn": {"id": "next", "status": "inProgress"}},
            )
        ],
    )
    latest = await control.replay_snapshot(user_id="owner", thread_id="thread")
    assert latest.through_sequence == 3
    assert latest.active_turn_id == "next"
    assert latest.visible_turn_ids == ("turn", "next")
    for after in (0, 1):
        assert [
            r.sequence
            for r in await read(
                memory, after_sequence=after, through_sequence=snapshot.through_sequence
            )
        ] == ([1] if after == 0 else [])
    empty = await control.replay_snapshot(user_id="unknown", thread_id="thread")
    assert empty.through_sequence == 0
    assert empty.visible_turn_ids == ()
    assert empty.active_turn_id is None


async def test_turn_keyset_pages_lazy_materialize_only_selected_history(case):
    """Cold first paint must not backfill the entire old archive."""
    control, memory = case
    async with memory._connection() as conn:
        await conn.executemany(
            """INSERT INTO chat_turns
               (user_id,session_id,turn_id,ordinal,kind,status,completed_at)
               VALUES ('owner','thread',$1,$2,'regular','completed',now())""",
            [(f"page-{i:03}", i + 1) for i in range(60)],
        )
    for i in range(60):
        turn_id = f"page-{i:03}"
        await control.append_protocol_records(
            user_id="owner",
            thread_id="thread",
            turn_id=turn_id,
            records=(
                ChatProtocolRecordWrite(
                    f"start-{turn_id}",
                    0,
                    "turn_started",
                    {
                        "turn": {"id": turn_id, "status": "inProgress"},
                    },
                ),
                ChatProtocolRecordWrite(
                    f"end-{turn_id}",
                    0,
                    "turn_completed",
                    {
                        "turn": {"id": turn_id, "status": "completed"},
                    },
                ),
            ),
        )
    async with memory._connection() as conn:
        await conn.execute("DELETE FROM chat_turn_history")
    cursor = None
    seen = []
    for expected_count in (25, 25, 10):
        snapshot = await control.replay_snapshot(
            user_id="owner",
            thread_id="thread",
            limit=25,
            before_sequence=cursor,
        )
        assert len(snapshot.visible_turn_ids) == expected_count
        page = [
            record
            async for batch in control.history_record_pages(
                user_id="owner",
                thread_id="thread",
                turn_ids=snapshot.visible_turn_ids,
                through_sequence=snapshot.through_sequence,
            )
            for record in batch
        ]
        assert {record.turn_id for record in page} == set(snapshot.visible_turn_ids)
        seen[0:0] = snapshot.visible_turn_ids
        async with memory._connection() as conn:
            materialized = await conn.fetchval("SELECT count(*) FROM chat_turn_history")
        assert materialized == len(seen)
        cursor = snapshot.before_sequence
        assert snapshot.has_more == (len(seen) < 60)
    assert cursor is None
    assert seen == [f"page-{i:03}" for i in range(60)]
