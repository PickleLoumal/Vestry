from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import asyncpg
import pytest

from vestry.infrastructure.rag.responses_loop_state_migration import (
    _upgrade_evidence_working_set,
    _upgrade_proposal_completion,
    migrate_responses_loop_state_v12,
    migrate_responses_loop_state_v13,
)
from vestry.runtime.durable_intent import stable_payload_sha256
from vestry.runtime.loop_state import ResponsesLoopState


def _legacy():
    state = ResponsesLoopState.create(
        visible_evidence_ids=("fact-a",),
        response_items=(
            {"type": "function_call_output", "call_id": "write-once", "output": "done"},
        ),
        executed_tool_call_count=1,
    ).to_payload()
    state["schema_version"] = 11
    state["proposal_text_only_closeout"] = True
    state["force_final_synthesis"] = True
    state["catalog_seen_evidence_ids"] = state.pop("visible_evidence_ids")
    state["catalog_delivered_risk_evidence_ids"] = ["fact-b"]
    return {
        "loop_state": state,
        "frontier_index": 1,
        "phase": "tool_frontier",
        "next_input": [{"content": "中文", "value": 1e-8}],
    }


def test_upgrade_preserves_tool_execution_and_merges_visible_evidence():
    original = _legacy()
    before = json.dumps(original, sort_keys=True)
    upgraded = _upgrade_evidence_working_set(original)
    assert upgraded["loop_state"]["schema_version"] == 12
    upgraded = _upgrade_proposal_completion(upgraded)
    state = ResponsesLoopState.model_validate(upgraded["loop_state"])
    assert state.visible_evidence_ids == ("fact-a", "fact-b")
    assert state.executed_tool_call_count == 1
    assert "force_final_synthesis" not in upgraded["loop_state"]
    assert state.response_items[0]["call_id"] == "write-once"
    assert upgraded["next_input"] == original["next_input"]
    assert json.dumps(original, sort_keys=True) == before
    assert "catalog_seen_evidence_ids" not in upgraded["loop_state"]


@pytest.fixture
async def database():
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("isolated PostgreSQL migration test needs VESTRY_TEST_POSTGRES_DSN")
    conn = await asyncpg.connect(dsn)
    schema = "test_evidence_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}"')
    await conn.execute("""
        CREATE TABLE chat_schema_migrations (name TEXT PRIMARY KEY);
        CREATE TABLE rag_intent_checkpoints (
            user_id TEXT, session_id TEXT, run_id TEXT, status TEXT,
            frontier_index BIGINT, checkpoint JSONB, checkpoint_hash TEXT,
            version BIGINT, lease_id TEXT,
            CONSTRAINT rag_intent_checkpoints_loop_state_v11_live CHECK (
                checkpoint #> '{loop_state,schema_version}' = '11'::jsonb
            )
        );
        CREATE TABLE rag_tool_continuations (
            user_id TEXT, session_id TEXT, call_id TEXT, status TEXT,
            snapshot JSONB, version BIGINT, lease_id TEXT, decision_id TEXT,
            CONSTRAINT rag_tool_continuations_loop_state_v11_live CHECK (
                snapshot #> '{loop_state,schema_version}' = '11'::jsonb
            )
        );
    """)

    class Memory:
        @asynccontextmanager
        async def _connection(self):
            yield conn

    try:
        yield conn, Memory()
    finally:
        await conn.execute("SET search_path TO public")
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


async def _seed(conn, *, corrupt=False):
    payload = _legacy()
    await conn.execute(
        "INSERT INTO rag_intent_checkpoints "
        "VALUES ('u','s','r','claimed',1,$1::jsonb,$2,8,'lease')",
        json.dumps(payload),
        "bad" if corrupt else stable_payload_sha256(payload),
    )
    await conn.execute(
        "INSERT INTO rag_tool_continuations "
        "VALUES ('u','s','call','resolved',$1::jsonb,7,'lease','decision')",
        json.dumps(payload),
    )


@pytest.mark.asyncio
async def test_transactional_migration_preserves_active_checkpoint_and_permission(
    database,
):
    conn, memory = database
    await _seed(conn)
    assert await migrate_responses_loop_state_v12(memory)
    assert await migrate_responses_loop_state_v13(memory)
    row = await conn.fetchrow("SELECT * FROM rag_intent_checkpoints")
    payload = json.loads(row["checkpoint"])
    assert row["checkpoint_hash"] == stable_payload_sha256(payload)
    assert (
        row["status"] == "claimed"
        and row["lease_id"] == "lease"
        and row["version"] == 8
    )
    assert ResponsesLoopState.model_validate(
        payload["loop_state"]
    ).visible_evidence_ids == ("fact-a", "fact-b")
    continuation = await conn.fetchrow("SELECT * FROM rag_tool_continuations")
    assert continuation["status"] == "resolved" and continuation["version"] == 7
    assert (
        continuation["decision_id"] == "decision"
        and continuation["lease_id"] == "lease"
    )
    assert json.loads(continuation["snapshot"])["loop_state"]["schema_version"] == 13
    assert "proposal_text_only_closeout" not in payload["loop_state"]
    assert await migrate_responses_loop_state_v13(memory) is False
    assert await migrate_responses_loop_state_v12(memory) is False
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "UPDATE rag_tool_continuations SET snapshot=$1::jsonb",
            json.dumps(_legacy()),
        )


@pytest.mark.asyncio
async def test_corrupt_checkpoint_rolls_back_data_constraints_and_marker(database):
    conn, memory = database
    await _seed(conn, corrupt=True)
    with pytest.raises(ValueError, match="corrupt"):
        await migrate_responses_loop_state_v12(memory)
    assert await conn.fetchval("SELECT count(*) FROM chat_schema_migrations") == 0
    assert (
        await conn.fetchval(
            "SELECT checkpoint #>> '{loop_state,schema_version}' "
            "FROM rag_intent_checkpoints"
        )
        == "11"
    )
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM pg_constraint "
            "WHERE conname = 'rag_intent_checkpoints_loop_state_v11_live' "
            "AND conrelid = 'rag_intent_checkpoints'::regclass"
        )
        == 1
    )


@pytest.mark.parametrize("legacy_closeout", [False, True])
def test_proposal_completion_upgrade_removes_only_retired_latches(legacy_closeout):
    original = _upgrade_evidence_working_set(_legacy())
    original["loop_state"]["proposal_text_only_closeout"] = legacy_closeout
    before = json.dumps(original, sort_keys=True)
    upgraded = _upgrade_proposal_completion(original)
    expected = dict(original["loop_state"])
    expected.pop("proposal_text_only_closeout")
    expected.pop("force_final_synthesis")
    expected["schema_version"] = 13
    assert upgraded == {**original, "loop_state": expected}
    assert json.dumps(original, sort_keys=True) == before
    ResponsesLoopState.model_validate(upgraded["loop_state"])
    with pytest.raises(ValueError):
        ResponsesLoopState.model_validate(original["loop_state"])


@pytest.mark.asyncio
async def test_v13_corrupt_checkpoint_preserves_v12_frontier_and_constraint(database):
    conn, memory = database
    await _seed(conn)
    await migrate_responses_loop_state_v12(memory)
    await conn.execute("UPDATE rag_intent_checkpoints SET checkpoint_hash='corrupt'")
    before = await conn.fetchrow("SELECT * FROM rag_tool_continuations")
    with pytest.raises(ValueError, match="corrupt"):
        await migrate_responses_loop_state_v13(memory)
    assert await conn.fetchval("SELECT count(*) FROM chat_schema_migrations") == 1
    assert await conn.fetchrow("SELECT * FROM rag_tool_continuations") == before
    assert (
        await conn.fetchval(
            "SELECT checkpoint #>> '{loop_state,schema_version}' "
            "FROM rag_intent_checkpoints"
        )
        == "12"
    )
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM pg_constraint "
            "WHERE conname = 'rag_intent_checkpoints_loop_state_v12_live' "
            "AND conrelid = 'rag_intent_checkpoints'::regclass"
        )
        == 1
    )
