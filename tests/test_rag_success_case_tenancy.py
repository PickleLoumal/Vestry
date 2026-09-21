from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.rag.models import Interaction
from vestry.infrastructure.rag.store import RagStore


@pytest.mark.asyncio
async def test_feedback_success_case_is_persisted_as_private_user_data() -> None:
    store = object.__new__(RagStore)
    store.upsert = AsyncMock()
    answer = AnswerAttributor.compile(
        raw_markdown="Demo User, the purchase is affordable.",
        evidence=AttributionRun.open(
            run_id="interaction-1",
            session_id="session-1",
        ).freeze(),
    )
    interaction = Interaction(
        interaction_id="interaction-1",
        session_id="session-1",
        query="Can I afford this purchase?",
        response_summary="This caller-supplied mirror must not be used.",
        document=answer.document,
        attribution=answer.attribution,
        tools_used=["quant_get_balance"],
        created_at=datetime.now(UTC),
        feedback_vote=1,
    )

    await store.upsert_validated_success_case(interaction, user_id="demo-user")

    metadata = store.upsert.await_args.kwargs["metadatas"][0]
    assert metadata["owner_user_id"] == "demo-user"
    assert metadata["visibility_scope"] == "private"
    stored_document = store.upsert.await_args.kwargs["documents"][0]
    assert "Answer: Demo User, the purchase is affordable." in stored_document
    assert "caller-supplied mirror" not in stored_document


@pytest.mark.asyncio
async def test_feedback_success_case_rejects_non_answer_interaction() -> None:
    store = object.__new__(RagStore)
    store.upsert = AsyncMock()
    interaction = Interaction(
        interaction_id="permission-1",
        session_id="session-1",
        query="Approve this tool?",
        response_summary="Approved.",
        interaction_kind="tool_permission_decision",
    )

    with pytest.raises(ValueError, match="canonical answer document"):
        await store.upsert_validated_success_case(interaction, user_id="demo-user")

    store.upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_success_case_query_applies_current_user_visibility_scope() -> None:
    seen: dict[str, object] = {}

    class _Embedder:
        async def embed(
            self,
            _texts: list[str],
            *,
            input_type: str,
            user_id: str | None,
        ) -> SimpleNamespace:
            assert input_type == "query"
            assert user_id == "demo-user"
            return SimpleNamespace(embeddings=[[0.1, 0.2]])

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
