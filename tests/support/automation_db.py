from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import asyncpg
import pytest

from vestry.automation.postgres import PostgresAutomationStore
from vestry.config import get_settings
from vestry.infrastructure.runtime_store.store import RuntimeStore


@pytest.fixture
async def automation_db() -> AsyncIterator[
    tuple[RuntimeStore, PostgresAutomationStore, str]
]:
    dsn = get_settings().runtime_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        has_schema = await conn.fetchval("select to_regclass('memory.automations')")
        await conn.close()
    except Exception:
        pytest.skip("RuntimeStore PostgreSQL not available")
    if has_schema is None:
        pytest.skip("Automation migration is not applied")

    memory = RuntimeStore(
        dsn=dsn,
    )
    store = PostgresAutomationStore(memory=memory)
    user_id = f"automation-test-{uuid4().hex[:12]}"
    try:
        yield memory, store, user_id
    finally:
        async with memory._connection() as db:
            await db.execute(
                "delete from memory.automations where user_id = $1", user_id
            )
        await memory.close()
