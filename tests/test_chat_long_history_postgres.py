"""Bound archive work to retained rows under custom and generic query plans."""

import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from benchmarks.chat_runtime.long_history import seed
from tests.test_chat_history_projection_postgres import case as case
from vestry.runtime.chat_history_projection import history_record_pages
from vestry.runtime.chat_turn_control import PostgresChatTurnControl

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_HISTORY_TEST_DSN"), reason="Requires isolated PostgreSQL"
)


def scanned_records(plan):
    count = 0
    if plan.get("Relation Name") == "chat_protocol_records":
        count += (plan["Actual Rows"] + plan.get("Rows Removed by Filter", 0)) * plan[
            "Actual Loops"
        ]
    return count + sum(scanned_records(child) for child in plan.get("Plans", ()))


async def prepared_plan(conn, sql, args, mode):
    # EXPLAIN <parameterized query> is not proof of a generic prepared plan.
    statement = await conn.prepare(sql)
    await statement.fetch(*args)
    literals = []
    for parameter, value in zip(statement.get_parameters(), args, strict=True):
        sql_type = await conn.fetchval(
            "SELECT format_type($1::oid,NULL)", parameter.oid
        )
        literals.append(
            await conn.fetchval(f"SELECT quote_nullable($1::{sql_type})", value)
        )
    plan = json.loads(
        await conn.fetchval(
            f'EXPLAIN (ANALYZE, FORMAT JSON) EXECUTE "{statement.get_name()}"('
            + ",".join(literals)
            + ")"
        )
    )[0]["Plan"]
    counts = await conn.fetchrow(
        "SELECT generic_plans,custom_plans FROM pg_prepared_statements WHERE name=$1",
        statement.get_name(),
    )
    assert (
        counts["generic_plans" if mode == "force_generic_plan" else "custom_plans"] >= 2
    )
    return plan


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
@pytest.mark.parametrize("scope", ["all", "page"])
async def test_compact_replay_seeks_beyond_archived_tokens(case, mode, scope):
    _, memory = case
    async with memory._connection() as conn:
        await seed(conn, "scaling", 200, 100)
        await conn.execute("ANALYZE chat_protocol_records")
        await conn.execute("ANALYZE chat_turn_history")
        await conn.execute("ANALYZE chat_turns")
    queries = []

    @asynccontextmanager
    async def connection():
        async with memory._connection() as conn:
            await conn.execute("SELECT set_config('plan_cache_mode',$1,false)", mode)

            async def fetch(sql, *args):
                queries.append((sql, args))
                return await conn.fetch(sql, *args)

            yield SimpleNamespace(fetch=fetch)

    selected = tuple(f"turn-{i}" for i in range(175, 200)) if scope == "page" else None
    actual = [
        r
        async for page in history_record_pages(
            SimpleNamespace(_connection=connection),
            "owner",
            "scaling",
            through_sequence=20000,
            turn_ids=selected,
        )
        for r in page
    ]
    expected_turns = range(175, 200) if scope == "page" else range(200)
    expected = [i * 100 + offset for i in expected_turns for offset in (1, 99, 100)]
    assert [record.sequence for record in actual] == expected
    # Counting database work, not elapsed milliseconds, catches both a full raw
    # archive join and repeated full scans for individual payload pages.
    scanned = 0
    work = []
    async with memory._connection() as conn:
        await conn.execute("SELECT set_config('plan_cache_mode',$1,false)", mode)
        for sql, args in queries:
            plan = await prepared_plan(conn, sql, args, mode)
            count = scanned_records(plan)
            work.append((sql, count, plan))
            scanned += count
    assert scanned <= len(expected) + 10, json.dumps(work)


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
async def test_context_lookup_uses_kind_index_in_prepared_plans(case, mode):
    _, memory = case
    async with memory._connection() as conn:
        await seed(conn, "scaling", 200, 100)
        await conn.execute("""INSERT INTO chat_protocol_records
            (user_id,thread_id,turn_id,sequence,source_key,source_sequence,
             record_kind,payload,context_only)
            SELECT 'owner','scaling','turn-'||n,20001+n,'ctx-'||n,0,
                   'context_marker','{"markerKind":"response_item","item":{}}'::jsonb,true
            FROM generate_series(0,199) n""")
        await conn.execute("ANALYZE chat_protocol_records")
        await conn.execute("ANALYZE chat_turns")
    queries = []

    @asynccontextmanager
    async def connection():
        async with memory._connection() as conn:

            async def fetch(sql, *args):
                queries.append((sql, args))
                return await conn.fetch(sql, *args)

            yield SimpleNamespace(fetch=fetch)

    control = PostgresChatTurnControl(
        memory=SimpleNamespace(_connection=connection), event_store=None
    )
    assert not await control._context_marker_records(
        user_id="owner",
        thread_id="scaling",
        marker_kinds=("context_checkpoint",),
        newest_first=True,
        limit=1,
    )
    async with memory._connection() as conn:
        await conn.execute("SELECT set_config('plan_cache_mode',$1,false)", mode)
        for sql, args in queries:
            assert scanned_records(await prepared_plan(conn, sql, args, mode)) <= 1


async def test_raw_reconnect_keeps_every_missing_delta_at_snapshot_boundary(case):
    _, memory = case
    async with memory._connection() as conn:
        await seed(conn, "scaling", 20, 100)
    records = [
        r
        async for page in history_record_pages(
            memory,
            "owner",
            "scaling",
            after_sequence=1975,
            through_sequence=1995,
        )
        for r in page
    ]
    assert [r.sequence for r in records] == list(range(1976, 1996))
    assert all(r.record_kind == "item_delta" for r in records)
    assert not [
        r
        async for page in history_record_pages(
            memory,
            "other",
            "scaling",
            through_sequence=2000,
        )
        for r in page
    ]
