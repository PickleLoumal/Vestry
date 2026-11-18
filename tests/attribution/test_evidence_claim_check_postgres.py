"""Claim checks use the existing records, a bounded read, and the turn's owner."""

import json
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.infrastructure.runtime_store.attribution_records import (
    create_attribution_records,
    snapshot_frontier,
)
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.contracts import EvidenceFrontierUpdatedEvent


@pytest_asyncio.fixture
async def database():
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    conn = await asyncpg.connect(dsn)
    schema = "claim_check_" + uuid4().hex
    await conn.execute(f"CREATE SCHEMA {schema}")
    await conn.execute(f"SET search_path TO {schema}")
    await create_attribution_records(conn)
    await conn.execute("""CREATE TABLE chat_run_events (
        global_seq bigserial PRIMARY KEY, run_id text, session_id text, user_id text,
        seq int, item_kind text, event jsonb, created_at timestamptz DEFAULT now(),
        UNIQUE(run_id,item_kind,seq));
        CREATE TABLE chat_turns(user_id text, session_id text, turn_id text);""")

    class Memory:
        _parse_jsonb = staticmethod(json.loads)

        @asynccontextmanager
        async def _connection(self):
            yield conn

    try:
        yield conn, ChatRunEventStore(memory=Memory())
    finally:
        await conn.execute("RESET search_path")
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()


async def query_records(n=1000, aggregate=False):
    service, _ = engine(n=n)
    runtime = NativeRuntime(service, run_id="claim-run", session_id="origin-session")
    views = (
        [
            {
                "name": "selected",
                "source": "tx",
                "aggregates": [
                    {"name": "total", "op": "sum", "field": "amount"},
                ],
            }
        ]
        if aggregate
        else []
    )
    await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": views,
            "outputs": ["selected" if aggregate else "tx"],
        }
    )
    return runtime.run.publish_records()


def notification(snapshot):
    return EvidenceFrontierUpdatedEvent(
        run_id=snapshot.run_id,
        sequence=1,
        frontier_version=1,
        frontier_size=len(snapshot.evidence),
        cause_call_id="native-call",
        frontier=snapshot_frontier(snapshot),
        evidence_records=snapshot,
        proof_status="available",
        proof_attempts=1,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("aggregate", [False, True])
async def test_records_and_notification_commit_once_with_selective_authorized_reads(
    database, aggregate
):
    conn, store = database
    snapshot = await query_records(aggregate=aggregate)
    event = notification(snapshot)
    payload = store._event_payload(event)
    assert "added" not in payload and "evidence_records" not in payload
    assert len(json.dumps(payload)) < 1000
    rows = await store.append_batch(
        run_id=snapshot.run_id,
        session_id=snapshot.session_id,
        user_id="owner",
        events=[event],
    )
    assert len(rows) == 1
    assert (
        await store.append_batch(
            run_id=snapshot.run_id,
            session_id=snapshot.session_id,
            user_id="owner",
            events=[event],
        )
        == rows
    )
    assert await conn.fetchval(
        "SELECT count(*) FROM rag_attribution_records WHERE kind='evidence'"
    ) == len(snapshot.evidence)
    assert len(snapshot.evidence) >= 1000
    await conn.execute(
        "INSERT INTO chat_turns VALUES ('owner','origin-session','claim-run'), "
        "('owner','fork-session','claim-run')"
    )
    root = next(item for item in snapshot.evidence if item.metadata.get("vql_result"))
    manifest = root.metadata["vql_result"]
    field = next(iter(manifest["rows"][0]["cells"]))
    reference = f"vql://results/{manifest['presentation_id']}#/rows/0/{field}"
    for session in ("origin-session", "fork-session"):
        selected = await store.resolve_evidence(
            user_id="owner",
            session_id=session,
            run_id=snapshot.run_id,
            frontier_version=1,
            references=[reference],
        )
        assert list(selected) == [reference]
        assert "vql_result" not in selected[reference].item.metadata
        assert (
            len(json.dumps({k: v.model_dump(mode="json") for k, v in selected.items()}))
            < 10000
        ), {
            key: len(json.dumps(value))
            for key, value in selected[reference].item.metadata.items()
        }
    for user, session, version in [
        ("foreign", "origin-session", 1),
        ("owner", "other-session", 1),
        ("owner", "origin-session", 99),
    ]:
        with pytest.raises(KeyError):
            await store.resolve_evidence(
                user_id=user,
                session_id=session,
                run_id=snapshot.run_id,
                frontier_version=version,
                references=[reference],
            )


@pytest.mark.asyncio
async def test_rejected_notification_rolls_back_its_records(database):
    conn, store = database
    snapshot = await query_records(n=2)
    await conn.execute(
        "ALTER TABLE chat_run_events ADD CONSTRAINT reject_event CHECK (false)"
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await store.append_batch(
            run_id=snapshot.run_id,
            session_id=snapshot.session_id,
            user_id="owner",
            events=[notification(snapshot)],
        )
    assert await conn.fetchval("SELECT count(*) FROM rag_attribution_records") == 0
    assert await conn.fetchval("SELECT count(*) FROM chat_run_events") == 0


@pytest.mark.asyncio
async def test_a_claim_check_cannot_read_evidence_from_a_later_frontier(database):
    from vestry.attribution.run import AttributionRun

    conn, store = database
    snapshot = await query_records(n=2)
    earlier = AttributionRun.open(
        run_id=snapshot.run_id, session_id=snapshot.session_id
    ).publish_records()
    await store.append_batch(
        run_id=snapshot.run_id,
        session_id=snapshot.session_id,
        user_id="owner",
        events=[
            notification(earlier),
            notification(snapshot).model_copy(
                update={"sequence": 2, "frontier_version": 2}
            ),
        ],
    )
    await conn.execute(
        "INSERT INTO chat_turns VALUES ('owner','origin-session','claim-run')"
    )
    reference = snapshot.handles[-1].model_reference
    assert (
        await store.resolve_evidence(
            user_id="owner",
            session_id=snapshot.session_id,
            run_id=snapshot.run_id,
            frontier_version=1,
            references=[reference],
        )
        == {}
    )
    assert reference in await store.resolve_evidence(
        user_id="owner",
        session_id=snapshot.session_id,
        run_id=snapshot.run_id,
        frontier_version=2,
        references=[reference],
    )


@pytest.mark.asyncio
async def test_record_and_event_writers_share_lifecycle_lock_order(database):
    import asyncio

    from vestry.infrastructure.runtime_store.attribution_records import append_snapshot

    conn, store = database
    snapshot = await query_records(n=2)
    other = await asyncpg.connect(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    schema = await conn.fetchval("SELECT current_schema()")
    await other.execute(f"SET search_path TO {schema}")
    task = None
    try:
        async with other.transaction():
            await append_snapshot(other, snapshot, user_id="owner")
            task = asyncio.create_task(
                store.append_batch(
                    run_id=snapshot.run_id,
                    session_id=snapshot.session_id,
                    user_id="owner",
                    events=[notification(snapshot)],
                )
            )
            await asyncio.sleep(0.05)
            assert not task.done()
            # A checkpoint's context marker needs this same run lock. A second
            # attribution-only lock would deadlock against event publication.
            await asyncio.wait_for(
                store._lock_run_lifecycle(other, run_id=snapshot.run_id), 1
            )
        assert len(await asyncio.wait_for(task, 5)) == 1
        assert await conn.fetchval(
            "SELECT count(*) FROM rag_attribution_records WHERE kind='evidence'"
        ) == len(snapshot.evidence)
    finally:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await other.close()


@pytest.mark.asyncio
async def test_committed_append_with_lost_ack_is_delivered_once(database):
    from tests.test_session_actor_rollout_items import (
        _admit_control_turn,
        _FakeCoordinator,
    )
    from vestry.runtime.chat_turn_control import InMemoryChatTurnControl
    from vestry.runtime.contracts import RunStartedEvent
    from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
    from vestry.runtime.session_actor import SessionActor

    conn, store = database
    intent = NullDurableIntentCheckpointStore()
    control = InMemoryChatTurnControl(intent_store=intent, event_store=store)
    actor = SessionActor(
        "ack-session",
        owner_user_id="owner",
        coordinator=_FakeCoordinator(),
        event_store=store,
        intent_checkpoint_store=intent,
        turn_control=control,
    )
    await _admit_control_turn(actor, run_id="ack-run", query="synthetic")
    subscriber = actor.attach(actor="owner")
    append = store.append_batch
    attempts = 0

    async def lose_first_ack(**kwargs):
        nonlocal attempts
        attempts += 1
        records = await append(**kwargs)
        if attempts == 1:
            raise ConnectionResetError("commit succeeded; acknowledgement lost")
        return records

    store.append_batch = lose_first_ack
    event = RunStartedEvent(
        run_id="ack-run", sequence=0, thread_id="ack-session", input="synthetic"
    )
    try:
        with pytest.raises(ConnectionResetError):
            await actor._enqueue_event(event)
        assert actor._pending == [event]
        assert subscriber.queue.empty()
        await actor._flush("ack-run")
        delivered = subscriber.queue.qsize()
        assert delivered > 0
        assert not actor._pending
        assert await conn.fetchval("SELECT count(*) FROM chat_run_events") == 1
        await actor._deliver_records(
            await append(
                run_id="ack-run",
                session_id="ack-session",
                user_id="owner",
                events=[event],
            )
        )
        assert subscriber.queue.qsize() == delivered
    finally:
        await actor.close()


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_LARGE_EVIDENCE"),
    reason="Opt-in 40,000-row storage regression",
)
@pytest.mark.asyncio
async def test_native_40000_rows_keep_complete_records_outside_the_event(database):
    conn, store = database
    snapshot = await query_records(n=40000)
    event = notification(snapshot)
    payload = store._event_payload(event)
    assert len(snapshot.evidence) == 200002
    assert len(json.dumps(payload).encode()) < 1000
    rows = await store.append_batch(
        run_id=snapshot.run_id,
        session_id=snapshot.session_id,
        user_id="owner",
        events=[event],
    )
    assert len(rows) == 1
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM rag_attribution_records WHERE kind='evidence'"
        )
        == 200002
    )
    assert await conn.fetchval("SELECT count(*) FROM chat_run_events") == 1
    await conn.execute(
        "INSERT INTO chat_turns VALUES ('owner','origin-session','claim-run')"
    )
    reference = snapshot.handles[-1].model_reference
    evidence = await store.resolve_evidence(
        user_id="owner",
        session_id="origin-session",
        run_id=snapshot.run_id,
        frontier_version=1,
        references=[reference],
    )
    assert evidence[reference].item.evidence_id == snapshot.evidence[-1].evidence_id
