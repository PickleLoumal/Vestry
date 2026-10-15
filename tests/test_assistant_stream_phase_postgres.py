"""Exercise provisional publication through real PostgreSQL constraints."""

import json
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from tests.test_chat_run_events_rollout_items import _final_identity, _run_output
from vestry.infrastructure.runtime_store.assistant_stream_phase_migration import (
    migrate_assistant_stream_phase,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_protocol import ChatProtocolProjector, fold_protocol_items
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import PostgresChatTurnControl
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    AssistantMessageDeltaEvent,
    AssistantMessageStartedEvent,
)

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_PHASE_TEST_DSN"), reason="Requires isolated PostgreSQL"
)


def _constraint(source, name):
    match = re.search(rf"constraint {name} check \(.*?\n    \)", source, re.I | re.S)
    assert match is not None
    return match.group()


@pytest.fixture
async def case():
    admin = await asyncpg.connect(os.environ["VESTRY_PHASE_TEST_DSN"])
    schema = "stream_phase_" + uuid4().hex
    await admin.execute(f"CREATE SCHEMA {schema}")
    pool = await asyncpg.create_pool(
        os.environ["VESTRY_PHASE_TEST_DSN"],
        min_size=1,
        max_size=2,
        server_settings={"search_path": schema + ",public"},
    )

    @asynccontextmanager
    async def connection():
        async with pool.acquire() as conn:
            yield conn

    memory = SimpleNamespace(_connection=connection)
    try:
        async with connection() as conn:
            await RuntimeStore()._create_table_if_needed(conn)
            await conn.execute("""INSERT INTO chat_turns(
                user_id,session_id,turn_id,ordinal,kind,status)
                VALUES ('owner','thread','turn',0,'regular','inProgress')""")
            # Begin at the actual pre-upgrade constraints, not a fake store.
            old = (
                ROOT
                / "supabase/migrations/20260816030000_assistant_phase_hardcut_v2.sql"
            ).read_text()
            for table in ("chat_run_events", "chat_protocol_records"):
                name = table + "_assistant_phase_required"
                await conn.execute(f"ALTER TABLE {table} ADD " + _constraint(old, name))
        yield memory
    finally:
        await pool.close()
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


async def test_old_constraint_reproduces_first_delta_failure_then_real_roundtrip(case):
    store = ChatRunEventStore(memory=case)
    fields = {
        "run_id": "turn",
        "item_id": "turn:assistant",
        "phase": None,
        "output_index": 0,
    }
    start = AssistantMessageStartedEvent(sequence=1, **fields)
    delta = AssistantMessageDeltaEvent(sequence=2, delta="Hello", **fields)
    with pytest.raises(asyncpg.CheckViolationError, match="assistant_phase_required"):
        await store.append_batch(
            run_id="turn", session_id="thread", user_id="owner", events=[start]
        )
    assert await migrate_assistant_stream_phase(case)
    assert not await migrate_assistant_stream_phase(case)
    control = PostgresChatTurnControl(memory=case, event_store=store)
    projector = ChatProtocolProjector(control)
    for event in (start, delta):
        records = await store.append_batch(
            run_id="turn", session_id="thread", user_id="owner", events=[event]
        )
        for record in records:
            assert record.event["phase"] is None
            await projector.project(record, user_id="owner", thread_id="thread")
    before = await control.protocol_records(user_id="owner", thread_id="thread")
    assert before[-1].payload["delta"] == "Hello"
    output = _run_output("Hello", run_id="turn", duration_ms=1)
    event = AnswerDocumentEvent(
        run_id="turn",
        sequence=3,
        document=output.document,
        attribution=output.attribution,
        final_response_identity=_final_identity("turn"),
    )
    for record in await store.append_batch(
        run_id="turn", session_id="thread", user_id="owner", events=[event]
    ):
        await projector.project(record, user_id="owner", thread_id="thread")
    records = await control.protocol_records(user_id="owner", thread_id="thread")
    items = fold_protocol_items(records)
    assert len(items) == 1
    assert items[0]["text"] == "Hello"
    assert items[0]["phase"] == "final_answer"


@pytest.mark.parametrize(
    "event_name",
    ["assistant_message_started", "assistant_message_delta", "assistant_message"],
)
@pytest.mark.parametrize(
    "phase", [None, "commentary", "final_answer", "invalid", 1, "missing"]
)
@pytest.mark.parametrize("status", ["completed", "retracted"])
async def test_event_constraints_match_public_phase_contract(
    case, event_name, phase, status
):
    await migrate_assistant_stream_phase(case)
    payload = {"event": event_name, "status": status}
    if phase != "missing":
        payload["phase"] = phase
    allowed = phase in ("commentary", "final_answer") or (
        phase is None and (event_name != "assistant_message" or status == "retracted")
    )
    async with case._connection() as conn:

        async def insert():
            await conn.execute(
                """INSERT INTO chat_run_events(run_id,session_id,seq,event)
                VALUES ('turn','thread',1,$1::jsonb)""",
                json.dumps(payload),
            )

        if allowed:
            await insert()
        else:
            with pytest.raises(asyncpg.CheckViolationError):
                await insert()


@pytest.mark.parametrize("kind", ["item_started", "item_completed"])
@pytest.mark.parametrize(
    "phase", [None, "commentary", "final_answer", "invalid", 1, "missing"]
)
@pytest.mark.parametrize("status", ["completed", "retracted"])
async def test_protocol_constraints_match_phase_contract(case, kind, phase, status):
    await migrate_assistant_stream_phase(case)
    item = {"id": "answer", "type": "agentMessage", "text": "Hello", "status": status}
    if phase != "missing":
        item["phase"] = phase
    allowed = phase in ("commentary", "final_answer") or (
        phase is None and (kind == "item_started" or status == "retracted")
    )
    async with case._connection() as conn:

        async def insert():
            await conn.execute(
                """INSERT INTO chat_protocol_records(
                user_id,thread_id,turn_id,sequence,source_key,source_sequence,record_kind,payload)
                VALUES ('owner','thread','turn',1,'test',1,$1,$2::jsonb)""",
                kind,
                json.dumps({"item": item}),
            )

        if allowed:
            await insert()
        else:
            with pytest.raises(asyncpg.CheckViolationError):
                await insert()


async def test_bootstrap_and_upgrade_install_identical_constraint_definitions(case):
    await migrate_assistant_stream_phase(case)
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text()
    async with case._connection() as conn:
        for table in ("chat_run_events", "chat_protocol_records"):
            name = table + "_assistant_phase_required"
            sql = (
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid=$1::regclass AND conname=$2"
            )
            upgraded = await conn.fetchval(sql, table, name)
            await conn.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
            await conn.execute(
                f"ALTER TABLE {table} ADD " + _constraint(bootstrap, name)
            )
            assert await conn.fetchval(sql, table, name) == upgraded
