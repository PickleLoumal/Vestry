"""Backpressured native result decoding uses one server cursor and exact values."""

import asyncio
import tracemalloc
from contextlib import aclosing
from decimal import Decimal
from time import perf_counter
from unittest.mock import patch

import pytest
from sqlalchemy import Integer, Numeric, column, event, func, select, text

from tests.vql.test_postgres_relations import database as _database
from vestry.postgres_relations import PostgresRelations

pytestmark = pytest.mark.usefixtures("database")
database = _database


def series(plan, count):
    source = (
        func.generate_series(1, count)
        .table_valued(column("ordinal", Integer))
        .render_derived(name="series")
    )
    return plan.bind(
        "rows",
        select(
            source.c.ordinal,
            source.c.ordinal.cast(Numeric(24, 4)).label("amount"),
        ),
    )


async def test_full_stream_retains_all_rows_without_collecting_them(database):
    peaks = []
    for count in (2000, 200000):
        plan = PostgresRelations()
        relation = series(plan, count)
        seen, total = 0, Decimal(0)
        started = perf_counter()
        tracemalloc.start()
        try:
            async with aclosing(
                plan.stream_results(database, {"records": relation})
            ) as stream:
                async for name, record in stream:
                    assert name == "records"
                    assert isinstance(record["amount"], Decimal)
                    seen += 1
                    total += record["amount"]
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert seen == count
        assert total == Decimal(count * (count + 1)) / 2
        peaks.append(peak)
        print({"rows": count, "peak_bytes": peak, "seconds": perf_counter() - started})
    # 100x rows must not require a growing client-side collection.
    assert peaks[1] < max(peaks[0] * 3, 4_000_000)


async def test_closing_partial_stream_releases_its_cursor_and_keeps_transaction(
    database,
):
    plan = PostgresRelations()
    relation = series(plan, 200000)
    statements, streams = [], []
    original = type(database).stream

    async def owned_stream(connection, *args, **kwargs):
        result = await original(connection, *args, **kwargs)
        streams.append(result)
        return result

    def capture(_connection, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(database.sync_connection, "before_cursor_execute", capture)
    try:
        with patch.object(type(database), "stream", owned_stream):
            async with aclosing(
                plan.stream_results(database, {"rows": relation})
            ) as stream:
                name, first = await anext(stream)
                assert name == "rows" and first["ordinal"] == 1
    finally:
        event.remove(database.sync_connection, "before_cursor_execute", capture)
    assert len(statements) == 1
    assert len(streams) == 1 and streams[0].closed
    assert await database.scalar(text("SELECT 42")) == 42


async def test_consumer_cancellation_closes_the_owned_stream(database):
    plan = PostgresRelations()
    relation = series(plan, 200000)
    received = asyncio.Event()
    streams = []
    original = type(database).stream

    async def capture(connection, *args, **kwargs):
        result = await original(connection, *args, **kwargs)
        streams.append(result)
        return result

    # Instrument the connection without substituting the database or its driver.
    async def consume():
        async with aclosing(
            plan.stream_results(database, {"rows": relation})
        ) as result:
            async for _ in result:
                received.set()
                await asyncio.Event().wait()

    with patch.object(type(database), "stream", capture):
        task = asyncio.create_task(consume())
        await received.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert len(streams) == 1 and streams[0].closed
    assert await database.scalar(text("SELECT 43")) == 43
