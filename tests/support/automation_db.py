from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import asyncpg
import pytest

from vestry.automation.postgres import PostgresAutomationStore
from vestry.config import get_settings
from vestry.infrastructure.rag.memory import MemoryService


@pytest.fixture
async def automation_db() -> AsyncIterator[
    tuple[MemoryService, PostgresAutomationStore, str]
]:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        has_schema = await conn.fetchval("select to_regclass('memory.automations')")
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    if has_schema is None:
        pytest.skip("Automation migration is not applied")

    memory = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=False,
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
