"""Isolated long-history benchmark. Explicit test DSN; disposable synthetic schema.

Run from the repository root with the venv active:
  python -m benchmarks.chat_runtime.long_history --dsn <isolated-test-dsn>
No provider calls or existing user records are read. Report warm call medians,
query plans and row counts; these are not browser or production latencies.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import asyncpg

from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_history_projection import history_record_pages, replay_snapshot
from vestry.runtime.chat_turn_control import PostgresChatTurnControl


async def seed(conn, thread: str, turns: int, records_per_turn: int):
    await conn.execute(
        """INSERT INTO chat_turns
        (user_id,session_id,turn_id,ordinal,kind,status,completed_at)
        SELECT 'owner',$1,'turn-'||n,n,'regular','completed',now()
        FROM generate_series(0,$2::int-1) n""",
        thread,
        turns,
    )
    await conn.execute(
        """INSERT INTO chat_turn_inputs
        (user_id,session_id,turn_id,ordinal,client_user_message_id,input,state,committed_at)
        SELECT 'owner',$1,'turn-'||n,i,'client-'||n||'-'||i,
          '[{"type":"text","text":"synthetic question"}]'::jsonb,'committed',now()
        FROM generate_series(0,$2::int-1) n CROSS JOIN generate_series(0,9) i""",
        thread,
        turns,
    )
    await conn.execute(
        """INSERT INTO chat_protocol_records
        (user_id,thread_id,turn_id,sequence,source_key,source_sequence,record_kind,payload)
        SELECT 'owner',$1,'turn-'||n,n::bigint*$3+i,'record-'||n||'-'||i,0,
          CASE i WHEN 1 THEN 'turn_started' WHEN $3 THEN 'turn_completed'
                 WHEN $3-1 THEN 'item_completed' ELSE 'item_delta' END,
          CASE i WHEN 1 THEN jsonb_build_object('turn',
            jsonb_build_object('id','turn-'||n,'status','inProgress'))
          WHEN $3 THEN jsonb_build_object('turn',
            jsonb_build_object('id','turn-'||n,'status','completed'))
          WHEN $3-1 THEN jsonb_build_object('atMs',1,'item',jsonb_build_object(
            'id','answer-'||n,'type','agentMessage','phase','final_answer',
            'text','complete synthetic answer'))
          ELSE jsonb_build_object('itemId','answer-'||n,
            'method','item/agentMessage/delta','delta','x') END
        FROM generate_series(0,$2::int-1) n CROSS JOIN generate_series(1,$3::int) i""",
        thread,
        turns,
        records_per_turn,
    )
    await conn.execute(
        """INSERT INTO chat_turn_history
        (user_id,thread_id,turn_id,projector_version,through_sequence,replay_sequences)
        SELECT 'owner',$1,'turn-'||n,2,(n::bigint+1)*$3,
          ARRAY[n::bigint*$3+1,(n::bigint+1)*$3-1,(n::bigint+1)*$3]
        FROM generate_series(0,$2::int-1) n""",
        thread,
        turns,
        records_per_turn,
    )


async def benchmark(dsn: str, sizes: list[int], records_per_turn: int, samples: int):
    schema = "longchat_" + uuid4().hex
    conn = await asyncpg.connect(dsn)
    queries = []

    class ObservedConnection:
        def __getattr__(self, name):
            method = getattr(conn, name)
            if name not in {"fetch", "fetchrow", "fetchval"}:
                return method

            async def call(sql, *args, **kwargs):
                queries.append((sql, args))
                return await method(sql, *args, **kwargs)

            return call

    @asynccontextmanager
    async def connection():
        yield ObservedConnection()

    results = []
    try:
        await conn.execute(f"CREATE SCHEMA {schema}")
        await conn.execute(f"SET search_path TO {schema},public")
        await RuntimeStore()._create_table_if_needed(conn)
        memory = SimpleNamespace(_connection=connection)
        control = PostgresChatTurnControl(memory=memory, event_store=None)
        for count in sizes:
            thread = f"thread-{count}"
            await seed(conn, thread, count, records_per_turn)
            for table in (
                "chat_turns",
                "chat_turn_inputs",
                "chat_protocol_records",
                "chat_turn_history",
            ):
                await conn.execute(f"ANALYZE {table}")
            latest = tuple(f"turn-{i}" for i in range(max(0, count - 25), count))

            async def replay(turn_ids, thread=thread, through=count * records_per_turn):
                rows = 0
                async for page in history_record_pages(
                    memory,
                    "owner",
                    thread,
                    through_sequence=through,
                    turn_ids=turn_ids,
                ):
                    rows += len(page)
                return rows

            operations = {
                "snapshot_25": partial(
                    replay_snapshot, memory, "owner", thread, limit=25
                ),
                "replay_25": partial(replay, latest),
                "replay_all": partial(replay, None),
                "input_miss": partial(
                    control.input_admission,
                    user_id="owner",
                    thread_id=thread,
                    client_user_message_id="new-client",
                    input_items=({"type": "text", "text": "new"},),
                ),
            }
            for name, operation in operations.items():
                queries.clear()
                await operation()
                plans = []
                # Preserve actual SQL parameters, including the cursor/turn scope.
                for sql, args in list(queries):
                    plan = json.loads(
                        await conn.fetchval(
                            "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, *args
                        )
                    )[0]
                    plans.append(plan)
                elapsed = []
                for _ in range(samples):
                    queries.clear()
                    started = time.perf_counter()
                    value = await operation()
                    elapsed.append((time.perf_counter() - started) * 1000)
                result = {
                    "turns": count,
                    "records": count * records_per_turn,
                    "operation": name,
                    "median_ms": round(statistics.median(elapsed), 3),
                    "min_ms": round(min(elapsed), 3),
                    "max_ms": round(max(elapsed), 3),
                    "rows": value if isinstance(value, int) else None,
                    "plans": plans,
                }
                results.append(result)
                print(
                    json.dumps({k: v for k, v in result.items() if k != "plans"}),
                    flush=True,
                )
        return results
    finally:
        await conn.execute("SET search_path TO public")
        await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        await conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 10000])
    parser.add_argument("--records-per-turn", type=int, default=50)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if min(args.sizes) < 1 or args.records_per_turn < 3 or args.samples < 1:
        parser.error(
            "positive sizes/samples and at least three records per turn are required"
        )
    result = asyncio.run(
        benchmark(args.dsn, args.sizes, args.records_per_turn, args.samples)
    )
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
