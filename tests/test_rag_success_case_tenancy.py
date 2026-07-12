from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from vestry.infrastructure.rag.models import Interaction
from vestry.infrastructure.rag.store import RagStore


@pytest.mark.asyncio
async def test_feedback_success_case_is_persisted_as_private_user_data() -> None:
    store = object.__new__(RagStore)
    store.upsert = AsyncMock()
    interaction = Interaction(
        interaction_id="interaction-1",
        session_id="session-1",
        query="Can I afford this trip?",
        response_summary="The trip is affordable.",
        markdown="Demo User, the trip is affordable.",
        tools_used=["travel_budget_builder"],
        created_at=datetime.now(timezone.utc),
        feedback_vote=1,
    )

    await store.upsert_validated_success_case(interaction, user_id="demo-user")

    metadata = store.upsert.await_args.kwargs["metadatas"][0]
    assert metadata["owner_user_id"] == "demo-user"
    assert metadata["visibility_scope"] == "private"


@pytest.mark.asyncio
async def test_success_case_query_applies_current_user_visibility_scope() -> None:
    seen: dict[str, object] = {}

    class _Embedder:
        def __call__(self, _texts: list[str]) -> list[list[float]]:
            return [[0.1, 0.2]]

    class _Connection:
        async def fetch(self, sql: str, *args: object) -> list[object]:
            seen["sql"] = sql
            seen["args"] = args
            return []

    @asynccontextmanager
    async def connection():
        yield _Connection()

    store = object.__new__(RagStore)
    store._embedder = _Embedder()
    store._connection = connection

    await store.query(
        "success_cases",
        "Can I afford this trip?",
        owner_user_id="demo-user",
    )

    assert seen["args"][-1] == "demo-user"
    sql = str(seen["sql"])
    assert "owner_user_id" in sql
    assert "visibility_scope" in sql
    assert "source_interaction_id" in sql
    assert "rag_conversations" in sql
