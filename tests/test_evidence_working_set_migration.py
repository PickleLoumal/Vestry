from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import asyncpg
import pytest

from vestry.infrastructure.runtime_store.responses_loop_state_migration import (
    _upgrade_answer_state,
    _upgrade_evidence_working_set,
    _upgrade_progress_history,
    _upgrade_progress_state,
    _upgrade_proposal_completion,
    migrate_responses_loop_state_v12,
    migrate_responses_loop_state_v13,
    migrate_responses_loop_state_v14,
    migrate_responses_loop_state_v15,
    migrate_responses_loop_state_v16,
    migrate_responses_loop_state_v17,
    responses_loop_state_live_check,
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
    state.pop("empty_response_count")
    state["repeated_frontier_count"] = 0
    state["last_frontier_fingerprint"] = "known-business-frontier"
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
    upgraded = _upgrade_progress_state(
        _upgrade_answer_state(_upgrade_progress_history(upgraded))
    )
    state = ResponsesLoopState.model_validate(upgraded["loop_state"])
    assert state.visible_evidence_ids == ("fact-a", "fact-b")
    assert state.executed_tool_call_count == 1
    assert state.empty_response_count == 0
    assert "force_final_synthesis" not in upgraded["loop_state"]
    assert state.response_items[0].call_id == "write-once"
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
    assert await migrate_responses_loop_state_v14(memory)
    assert await migrate_responses_loop_state_v15(memory)
    assert await migrate_responses_loop_state_v16(memory)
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
    assert json.loads(continuation["snapshot"])["loop_state"]["schema_version"] == 16
    assert "proposal_text_only_closeout" not in payload["loop_state"]
    assert await migrate_responses_loop_state_v13(memory) is False
    assert await migrate_responses_loop_state_v12(memory) is False
    assert await migrate_responses_loop_state_v14(memory) is False
    assert await migrate_responses_loop_state_v15(memory) is False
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
    ResponsesLoopState.model_validate(
        _upgrade_progress_state(
            _upgrade_answer_state(_upgrade_progress_history(upgraded))
        )["loop_state"]
    )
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


async def _seed_installed_v13(conn, memory, *, force_final_synthesis=False):
    """Reproduce the installed v13 contract that retained the removed latch."""
    await _seed(conn)
    await migrate_responses_loop_state_v12(memory)
    for table, column in (
        ("rag_intent_checkpoints", "checkpoint"),
        ("rag_tool_continuations", "snapshot"),
    ):
        await conn.execute(
            f"ALTER TABLE {table} DROP CONSTRAINT {table}_loop_state_v12_live"
        )
        payload = _upgrade_proposal_completion(_upgrade_evidence_working_set(_legacy()))
        payload["loop_state"]["force_final_synthesis"] = force_final_synthesis
        if column == "checkpoint":
            await conn.execute(
                f"UPDATE {table} SET {column}=$1::jsonb, checkpoint_hash=$2",
                json.dumps(payload),
                stable_payload_sha256(payload),
            )
        else:
            await conn.execute(
                f"UPDATE {table} SET {column}=$1::jsonb", json.dumps(payload)
            )
        await conn.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_loop_state_v13_live CHECK (("
            f"{column} #> '{{loop_state,schema_version}}' = '13'::jsonb AND "
            f"jsonb_typeof({column} #> '{{loop_state,force_final_synthesis}}') "
            "= 'boolean'"
            ") IS TRUE)"
        )
    await conn.execute(
        "INSERT INTO chat_schema_migrations (name) VALUES "
        "('20260913-responses-loop-state-v13-proposal-completion')"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_latch", [False, True])
async def test_installed_v13_repair_preserves_frontier_and_accepts_current_state(
    database,
    legacy_latch,
):
    conn, memory = database
    await _seed_installed_v13(conn, memory, force_final_synthesis=legacy_latch)
    before = dict(await conn.fetchrow("SELECT * FROM rag_intent_checkpoints"))
    current = _upgrade_proposal_completion(_upgrade_evidence_working_set(_legacy()))
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "UPDATE rag_intent_checkpoints SET checkpoint=$1::jsonb",
            json.dumps(current),
        )

    assert await migrate_responses_loop_state_v13(memory)
    after = dict(await conn.fetchrow("SELECT * FROM rag_intent_checkpoints"))
    assert json.loads(after.pop("checkpoint")) == current
    assert after.pop("checkpoint_hash") == stable_payload_sha256(current)
    before.pop("checkpoint")
    before.pop("checkpoint_hash")
    assert after == before
    continuation = await conn.fetchrow("SELECT * FROM rag_tool_continuations")
    assert json.loads(continuation["snapshot"]) == current
    assert (
        continuation["version"],
        continuation["lease_id"],
        continuation["decision_id"],
    ) == (7, "lease", "decision")
    assert await migrate_responses_loop_state_v13(memory) is False

    for table, column in (
        ("rag_intent_checkpoints", "checkpoint"),
        ("rag_tool_continuations", "snapshot"),
    ):
        await conn.execute(
            f"UPDATE {table} SET {column}=$1::jsonb", json.dumps(current)
        )
        for invalid in (
            _legacy(),
            {
                **current,
                "loop_state": {**current["loop_state"], "force_final_synthesis": False},
            },
        ):
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(
                    f"UPDATE {table} SET {column}=$1::jsonb", json.dumps(invalid)
                )


@pytest.mark.asyncio
async def test_installed_v13_corruption_rolls_back_repair(database):
    conn, memory = database
    await _seed_installed_v13(conn, memory)
    await conn.execute("UPDATE rag_intent_checkpoints SET checkpoint_hash='corrupt'")
    before = await conn.fetchrow("SELECT * FROM rag_tool_continuations")
    with pytest.raises(ValueError, match="corrupt"):
        await migrate_responses_loop_state_v13(memory)
    assert await conn.fetchrow("SELECT * FROM rag_tool_continuations") == before
    assert await conn.fetchval("SELECT count(*) FROM chat_schema_migrations") == 2
    current = _upgrade_proposal_completion(_upgrade_evidence_working_set(_legacy()))
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "UPDATE rag_tool_continuations SET snapshot=$1::jsonb", json.dumps(current)
        )


@pytest.mark.asyncio
async def test_current_v13_rows_survive_new_migration_identity(database):
    conn, memory = database
    await _seed(conn)
    await migrate_responses_loop_state_v12(memory)
    await migrate_responses_loop_state_v13(memory)
    before = await conn.fetchrow("SELECT * FROM rag_intent_checkpoints")
    await conn.execute("DELETE FROM chat_schema_migrations WHERE name LIKE '%v13%'")
    await conn.execute(
        "INSERT INTO chat_schema_migrations VALUES "
        "('20260913-responses-loop-state-v13-proposal-completion')"
    )
    assert await migrate_responses_loop_state_v13(memory)
    assert await conn.fetchrow("SELECT * FROM rag_intent_checkpoints") == before


@pytest.mark.asyncio
async def test_progress_history_migration_preserves_history_and_rolls_back_corruption(
    database,
):
    conn, memory = database
    await _seed(conn)
    await migrate_responses_loop_state_v12(memory)
    await migrate_responses_loop_state_v13(memory)
    await conn.execute(
        "INSERT INTO rag_intent_checkpoints "
        "SELECT user_id,session_id,'completed-history','completed',frontier_index,"
        "checkpoint,checkpoint_hash,version,lease_id FROM rag_intent_checkpoints"
    )
    historical = dict(
        await conn.fetchrow(
            "SELECT * FROM rag_intent_checkpoints WHERE run_id='completed-history'"
        )
    )
    original = dict(
        await conn.fetchrow("SELECT * FROM rag_intent_checkpoints WHERE run_id='r'")
    )
    continuation = dict(await conn.fetchrow("SELECT * FROM rag_tool_continuations"))
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET checkpoint_hash='corrupt' WHERE run_id='r'"
    )
    with pytest.raises(ValueError, match="corrupt"):
        await migrate_responses_loop_state_v14(memory)
    assert (
        dict(await conn.fetchrow("SELECT * FROM rag_tool_continuations"))
        == continuation
    )
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM pg_constraint "
            "WHERE conname='rag_intent_checkpoints_loop_state_v13_live' "
            "AND conrelid='rag_intent_checkpoints'::regclass"
        )
        == 1
    )
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET checkpoint_hash=$1 WHERE run_id='r'",
        original["checkpoint_hash"],
    )
    assert await migrate_responses_loop_state_v14(memory)
    assert (
        dict(
            await conn.fetchrow(
                "SELECT * FROM rag_intent_checkpoints WHERE run_id='completed-history'"
            )
        )
        == historical
    )
    await migrate_responses_loop_state_v15(memory)
    await migrate_responses_loop_state_v16(memory)
    live = await conn.fetchrow("SELECT * FROM rag_intent_checkpoints WHERE run_id='r'")
    state = ResponsesLoopState.model_validate(
        json.loads(live["checkpoint"])["loop_state"]
    )
    assert state.empty_response_count == 0
    assert (
        live["version"] == original["version"]
        and live["lease_id"] == original["lease_id"]
    )


@pytest.mark.asyncio
async def test_fresh_and_upgraded_constraints_preserve_recovery_boundary(database):
    conn, memory = database
    await migrate_responses_loop_state_v12(memory)
    await migrate_responses_loop_state_v13(memory)
    await migrate_responses_loop_state_v14(memory)
    await migrate_responses_loop_state_v15(memory)
    await migrate_responses_loop_state_v16(memory)
    await migrate_responses_loop_state_v17(memory)
    current = {"loop_state": ResponsesLoopState.create().to_payload()}
    invalid_states = [
        {},
        {"loop_state": None},
        {"loop_state": {**current["loop_state"], "schema_version": 12}},
        {"loop_state": {**current["loop_state"], "visible_evidence_ids": None}},
        *[
            {"loop_state": {**current["loop_state"], field: False}}
            for field in (
                "force_final_synthesis",
                "proposal_text_only_closeout",
                "catalog_seen_evidence_ids",
                "catalog_delivered_risk_evidence_ids",
                "emitted_source_urls",
                "onboarding_text_only_closeout",
                "answer_draft",
            )
        ],
    ]
    for table, column in (
        ("rag_intent_checkpoints", "checkpoint"),
        ("rag_tool_continuations", "snapshot"),
    ):
        fresh = "fresh_" + column
        await conn.execute(
            f"CREATE TEMP TABLE {fresh} "
            f"(status text, frontier_index int, {column} jsonb, "
            + responses_loop_state_live_check(column=column)
            + ")"
        )
        for target in (table, fresh):
            for payload in invalid_states:
                with pytest.raises(asyncpg.CheckViolationError):
                    await conn.execute(
                        f"INSERT INTO {target} (status,{column}) "
                        "VALUES ('claimed',$1::jsonb)",
                        json.dumps(payload),
                    )
            await conn.execute(
                f"INSERT INTO {target} (status,{column}) VALUES ('claimed',$1::jsonb)",
                json.dumps(current),
            )
            # Completed rows need not retain a resumable payload.
            await conn.execute(
                f"INSERT INTO {target} (status,{column}) VALUES ('completed','{{}}')"
            )
            if column == "checkpoint":
                for admitted in (
                    {"phase": "admitted", "frontier_index": 0},
                    {"phase": "admitted", "frontier_index": 0, "loop_state": None},
                ):
                    await conn.execute(
                        f"INSERT INTO {target} (status,frontier_index,{column}) "
                        "VALUES ('claimed',0,$1::jsonb)",
                        json.dumps(admitted),
                    )


@pytest.mark.parametrize("retained", [False, True])
def test_answer_state_migration_retains_draft_once_in_normal_history(retained):
    from vestry.runtime.transcript_items import response_item_from_message

    draft = response_item_from_message(
        role="assistant",
        content="A retained answer.",
        run_id="r",
        response_id="provider-r",
        item_id="answer-1",
        phase="final_answer",
        output_index=0,
        provider_turn=1,
    ).model_dump(mode="json", exclude_none=True)
    state = ResponsesLoopState.create().to_payload()
    state.pop("empty_response_count")
    state.update(
        schema_version=14,
        answer_draft=draft,
        seen_frontier_fingerprints=[],
        repeated_frontier_count=0,
    )
    if retained:
        state["response_items"] = [draft]
    before = json.dumps(state, sort_keys=True)
    migrated = _upgrade_answer_state({"loop_state": state})["loop_state"]
    assert "answer_draft" not in migrated
    assert migrated["schema_version"] == 15
    assert migrated["response_items"] == [draft]
    assert json.dumps(state, sort_keys=True) == before
