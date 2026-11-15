"""Bound archive work to retained rows under custom and generic query plans."""

import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from benchmarks.chat_runtime.long_history import seed
from tests.test_chat_history_projection_postgres import case as case
from vestry.runtime.chat_history_projection import history_record_pages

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
    async with memory._connection() as conn:
        await conn.execute("SELECT set_config('plan_cache_mode',$1,false)", mode)
        for sql, args in queries:
            plan = json.loads(
                await conn.fetchval("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, *args)
            )[0]["Plan"]
            scanned += scanned_records(plan)
    assert scanned <= len(expected) + 10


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
