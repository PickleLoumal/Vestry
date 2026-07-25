from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import pytest

from benchmarks.vestry_loop.old_arm_accounting import (
    ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT,
    AccountingJobSpec,
    RunAccountingBarrierStore,
)

pytestmark = pytest.mark.asyncio


class _PoolMemory:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    @asynccontextmanager
    async def _connection(self):
        async with self._pool.acquire() as connection:
            await connection.execute("SET search_path = memory, public")
            yield connection


async def test_old_observer_matches_shared_postgres_contract() -> None:
    dsn = os.getenv("VESTRY_TEST_OLD_ARM_ACCOUNTING_DSN")
    if not dsn:
        pytest.skip("VESTRY_TEST_OLD_ARM_ACCOUNTING_DSN is not configured")

    import asyncpg

    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    try:
        suffix = uuid4().hex
        user_id = str(uuid4())
        session_id = f"old-accounting-session-{suffix}"
        run_id = f"old-accounting-run-{suffix}"
        event = {
            "event": "run_completed",
            "run_id": run_id,
            "sequence": 0,
        }
        async with pool.acquire() as connection:
            await connection.execute("SET search_path = memory, public")
            await connection.execute(
                """
                INSERT INTO chat_run_events (
                    run_id, session_id, user_id, seq, item_kind, event
                ) VALUES ($1, $2, $3, 0, 'emitted_event', $4::jsonb)
                """,
                run_id,
                session_id,
                user_id,
                json.dumps(event, sort_keys=True),
            )

        memory = _PoolMemory(pool)
        first = RunAccountingBarrierStore(memory_service=memory)
        second = RunAccountingBarrierStore(memory_service=memory)
        job = AccountingJobSpec(
            job_id=f"{run_id}:session_title:0001",
            job_kind="session_title",
        )

        opened = await asyncio.gather(
            first.open_after_terminal(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                terminal_event="run_completed",
                expected_jobs=(job,),
            ),
            second.open_after_terminal(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                terminal_event="run_completed",
                expected_jobs=(job,),
            ),
        )
        assert opened[0].manifest_fingerprint == opened[1].manifest_fingerprint

        await first.register_job(user_id=user_id, run_id=run_id, job=job)
        await first.seal(user_id=user_id, run_id=run_id)
        await first.mark_job_running(user_id=user_id, run_id=run_id, job=job)
        await first.complete_job(user_id=user_id, run_id=run_id, job=job)
        snapshot = await second.get(user_id=user_id, run_id=run_id)

        assert ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT == (
            "sha256:d8a31512088d2f85ea8dc5ecd993b428248df8b41cdb4c11c0bf9c4b73e5fa49"
        )
        assert snapshot.quiescent is True
        assert snapshot.expected_jobs == snapshot.registered_jobs == 1
        assert snapshot.terminal_jobs == 1
        assert snapshot.failed_jobs == snapshot.cancelled_jobs == 0

        async with pool.acquire() as connection:
            await connection.execute("SET search_path = memory, public")
            events = await connection.fetch(
                """
                SELECT event_type, job_id, job_kind
                FROM rag_run_accounting_events
                WHERE user_id = $1 AND run_id = $2
                ORDER BY event_seq
                """,
                user_id,
                run_id,
            )
            columns = await connection.fetch(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'memory'
                  AND table_name = 'rag_run_accounting_events'
                ORDER BY ordinal_position
                """
            )
        assert [str(row["event_type"]) for row in events] == [
            "terminal_observed",
            "job_expected",
            "job_registered",
            "barrier_sealed",
            "job_started",
            "job_completed",
        ]
        assert {str(row["column_name"]) for row in columns}.isdisjoint(
            {"payload", "prompt", "arguments", "output", "error"}
        )
    finally:
        await pool.close()
