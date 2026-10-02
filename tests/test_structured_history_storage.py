"""
Persistence and session-history shape for structured interaction artifacts.

Requires PostgreSQL runtime storage; skipped when unreachable.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.config import get_settings
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.infrastructure.runtime_store.models import Interaction


def _attributed_answer_fields(
    *,
    run_id: str,
    session_id: str,
    text: str,
) -> dict[str, object]:
    answer = AnswerAttributor.compile(
        raw_markdown=text,
        evidence=AttributionRun.open(
            run_id=run_id,
            session_id=session_id,
        ).freeze(),
    )
    return {
        "document": answer.document,
        "attribution": answer.attribution,
    }






async def _rag_connect_or_skip() -> str:
    dsn = get_settings().runtime_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("Runtime PostgreSQL not available")
    return dsn


async def _ensure_attribution_store(service: RuntimeStore) -> None:
    async with service._connection():
        pass


@pytest.fixture
async def memory_service():
    dsn = await _rag_connect_or_skip()
    svc = RuntimeStore(
        dsn=dsn,
    )
    await svc.initialize()
    await _ensure_attribution_store(svc)
    yield svc
    await svc.close()












@pytest.mark.asyncio
async def test_store_and_retrieve_attributed_interaction(
    memory_service: RuntimeStore,
):
    session_id = f"test-struct-{uuid.uuid4().hex[:12]}"
    interaction_id = str(uuid.uuid4())
    answer_fields = _attributed_answer_fields(
        run_id=interaction_id,
        session_id=session_id,
        text="Net worth remains stable.",
    )

    interaction = Interaction(
        interaction_id=interaction_id,
        session_id=session_id,
        query="q-structured",
        response_summary="summary",
        tools_used=["quant_get_balance"],
        thinking_steps=None,
        thinking_start_ms=None,
        success=True,
        created_at=datetime.now(UTC),
        **answer_fields,
    )

    await memory_service.store_interaction(interaction)
    rows = await memory_service.retrieve_session_history(session_id, limit=5)
    assert len(rows) == 1
    got = rows[0]

    assert got.document == interaction.document
    assert got.attribution == interaction.attribution
    assert got.response_summary == "Net worth remains stable."

    async with memory_service._connection() as conn:
        row = await conn.fetchrow(
            "SELECT document, attribution FROM rag_conversations WHERE id = $1",
            interaction.interaction_id,
        )
    assert row is not None
    stored_document = (
        json.loads(row["document"])
        if isinstance(row["document"], str)
        else row["document"]
    )
    stored_attribution = (
        json.loads(row["attribution"])
        if isinstance(row["attribution"], str)
        else row["attribution"]
    )
    assert stored_document == interaction.document.model_dump(mode="json")
    assert stored_attribution == interaction.attribution.model_dump(mode="json")

    deleted = await memory_service.delete_session(session_id)
    assert deleted >= 1
