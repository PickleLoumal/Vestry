"""
Persistence and session-history shape for structured interaction artifacts.

Requires PostgreSQL RAG (settings.rag_dsn) with pgvector; skipped when unreachable.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.config import get_settings
from vestry.infrastructure.rag.digest import SessionDigestService
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import Interaction, SessionDigest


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


def _deterministic_embedding(text: str, dim: int) -> list[float]:
    """Stable fake embedding for integration tests (no Voyage)."""
    vec: list[float] = []
    n = 0
    while len(vec) < dim:
        digest = hashlib.sha256(f"{text}\0{n}".encode()).digest()
        for b in digest:
            vec.append((b / 127.5) - 1.0)
            if len(vec) >= dim:
                return vec[:dim]
        n += 1
    return vec[:dim]


class _FakeVoyageEmbedder:
    def __init__(self, dim: int) -> None:
        self._dim = dim

    async def embed(
        self,
        texts: list[str],
        *,
        input_type: str,
        user_id: str | None,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            embeddings=[
                _deterministic_embedding(text, self._dim) for text in texts
            ]
        )


async def _rag_connect_or_skip() -> str:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    return dsn


async def _ensure_attribution_store(service: MemoryService) -> None:
    async with service._connection():
        pass


@pytest.fixture
async def memory_service():
    dsn = await _rag_connect_or_skip()
    svc = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=False,
    )
    await svc.initialize()
    await _ensure_attribution_store(svc)
    yield svc
    await svc.close()


@pytest.fixture
async def tiered_memory_service():
    dsn = await _rag_connect_or_skip()
    svc = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=True,
    )
    await svc.initialize()
    await _ensure_attribution_store(svc)
    yield svc
    await svc.close()


class _StubSessionDigestService(SessionDigestService):
    async def _call_llm_for_digest(self, user_prompt: str) -> str:
        return json.dumps(
            {
                "summary": f"Digest for {user_prompt.splitlines()[0]}",
                "key_insights": ["carry tool runtime state"],
                "query_themes": ["general"],
                "entities_extracted": [],
                "emotional_tone": "neutral",
                "importance_weight": 1.0,
            }
        )


@pytest.mark.asyncio
async def test_digest_preserves_tool_runtime_state_through_compaction() -> None:
    older_state = {
        "discovered_capabilities": [
            {
                "tool_ref": "analysis_tool@1",
                "schema_digest": "sha256:test-analysis",
                "catalog_revision": "sha256:test-catalog",
                "discovered_at_turn": 1,
                "source": "bm25",
            }
        ],
        "permission_overrides": {"call-gated-1": "deny"},
        "content_replacements": [
            {
                "call_id": "call_search_1",
                "tool_name": "tool_search",
                "persisted": True,
                "original_char_count": 16_384,
                "model_char_count": 384,
                "reference_id": "tr_123",
                "replacement_reason": "persist_above_chars",
            }
        ],
        "tool_result_refs": [
            {
                "reference_id": "tr_123",
                "session_id": "sess-compact-1",
                "tool_name": "tool_search",
                "call_id": "call_search_1",
                "path": "/tmp/tool-results/tr_123.json",
                "content_hash": "abc123",
                "size_bytes": 2048,
                "created_at": "2026-03-31T00:00:00+00:00",
                "summary": "Discovered search results",
                "preview": {"summary": "Discovered search results"},
                "reference_kind": "json_ref",
                "fetch_tool_name": "tool_result_fetch",
            }
        ],
    }
    newer_state = {
        "discovered_capabilities": [],
        "permission_overrides": {"call-gated-1": "allow"},
        "content_replacements": [
            {
                "call_id": "call_scan_1",
                "tool_name": "context_preflight",
                "persisted": False,
                "original_char_count": 320,
                "model_char_count": 320,
                "reference_id": None,
                "replacement_reason": None,
            }
        ],
        "tool_result_refs": [],
    }
    interactions = [
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id="sess-compact-1",
            query="Resume my analysis",
            response_summary="Recent step",
            tools_used=["context_preflight"],
            interaction_metadata={"tool_runtime_state": newer_state},
            created_at=datetime.now(timezone.utc),
            **_attributed_answer_fields(
                run_id="run-compact-1-new",
                session_id="sess-compact-1",
                text="Recent step",
            ),
        ),
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id="sess-compact-1",
            query="Find deferred tools",
            response_summary="Older step",
            tools_used=["tool_search"],
            interaction_metadata={"tool_runtime_state": older_state},
            created_at=datetime.now(timezone.utc),
            **_attributed_answer_fields(
                run_id="run-compact-1-old",
                session_id="sess-compact-1",
                text="Older step",
            ),
        ),
    ]
    service = _StubSessionDigestService(memory_service=MagicMock())

    digest = await service._generate_digest("sess-compact-1", interactions)

    tool_runtime_state = getattr(digest, "tool_runtime_state", None)
    assert tool_runtime_state is not None
    assert tuple(
        item["tool_ref"] for item in tool_runtime_state["discovered_capabilities"]
    ) == ("analysis_tool@1",)
    assert tool_runtime_state["permission_overrides"] == {"call-gated-1": "allow"}
    assert {
        record["call_id"] for record in tool_runtime_state["content_replacements"]
    } == {
        "call_scan_1",
        "call_search_1",
    }
    assert {
        reference["reference_id"]
        for reference in tool_runtime_state["tool_result_refs"]
    } == {"tr_123"}


@pytest.mark.asyncio
async def test_digest_captures_permission_continuation_runtime_state() -> None:
    chat_turn_state = {
        "discovered_capabilities": [],
        "permission_overrides": {},
        "content_replacements": [],
        "tool_result_refs": [],
    }
    permission_state = {
        "discovered_capabilities": [
            {
                "tool_ref": "analysis_tool@1",
                "schema_digest": "sha256:test-analysis",
                "catalog_revision": "sha256:test-catalog",
                "discovered_at_turn": 1,
                "source": "bm25",
            }
        ],
        "permission_overrides": {"call-gated-1": "allow"},
        "content_replacements": [
            {
                "call_id": "call_search_1",
                "tool_name": "tool_search",
                "persisted": True,
                "original_char_count": 16_384,
                "model_char_count": 384,
                "reference_id": "tr_123",
                "replacement_reason": "persist_above_chars",
            }
        ],
        "tool_result_refs": [
            {
                "reference_id": "tr_123",
                "session_id": "sess-compact-2",
                "tool_name": "tool_search",
                "call_id": "call_search_1",
                "path": "/tmp/tool-results/tr_123.json",
                "content_hash": "abc123",
                "size_bytes": 2048,
                "created_at": "2026-03-31T00:00:00+00:00",
                "summary": "Discovered search results",
                "preview": {"summary": "Discovered search results"},
                "reference_kind": "json_ref",
                "fetch_tool_name": "tool_result_fetch",
            }
        ],
    }
    interactions = [
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id="sess-compact-2",
            query="Resume my analysis",
            response_summary="Recent step",
            tools_used=["context_preflight"],
            interaction_kind="chat_turn",
            interaction_metadata={"tool_runtime_state": chat_turn_state},
            created_at=datetime.now(timezone.utc),
            **_attributed_answer_fields(
                run_id="run-compact-2-chat",
                session_id="sess-compact-2",
                text="Recent step",
            ),
        ),
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id="sess-compact-2",
            query="Approved tool permission for tool_search.",
            response_summary="Permission approved.",
            tools_used=["tool_search"],
            interaction_kind="tool_permission_decision",
            interaction_metadata={"tool_runtime_state": permission_state},
            created_at=datetime.now(timezone.utc),
        ),
    ]
    memory = SimpleNamespace(
        count_short_interactions=AsyncMock(return_value=1),
        retrieve_session_from_short=AsyncMock(return_value=interactions),
        store_digest=AsyncMock(),
        mark_short_as_digested=AsyncMock(),
    )
    service = _StubSessionDigestService(memory_service=memory, threshold=1)

    digest = await service.maybe_digest_session("sess-compact-2", force=True)

    assert digest is not None
    assert digest.tool_runtime_state is not None
    assert tuple(
        item["tool_ref"]
        for item in digest.tool_runtime_state["discovered_capabilities"]
    ) == ("analysis_tool@1",)
    assert digest.tool_runtime_state["permission_overrides"] == {
        "call-gated-1": "allow"
    }
    assert [
        reference["reference_id"]
        for reference in digest.tool_runtime_state["tool_result_refs"]
    ] == ["tr_123"]


@pytest.mark.asyncio
async def test_store_and_retrieve_latest_digest_round_trips_tool_runtime_state(
    tiered_memory_service: MemoryService,
):
    session_id = f"digest-runtime-{uuid.uuid4().hex[:8]}"
    user_id = f"user-{uuid.uuid4().hex[:8]}"
    digest = SessionDigest(
        id=str(uuid.uuid4()),
        session_id=session_id,
        summary="Digest summary",
        key_insights=["keep runtime state"],
        tools_used=["tool_search"],
        entities_extracted=[],
        emotional_tone="neutral",
        interaction_count=2,
        query_themes=["general"],
        tool_runtime_state={
            "discovered_capabilities": [
                {
                    "tool_ref": "analysis_tool@1",
                    "schema_digest": "sha256:test-analysis",
                    "catalog_revision": "sha256:test-catalog",
                    "discovered_at_turn": 1,
                    "source": "bm25",
                }
            ],
            "permission_overrides": {"call-gated-1": "allow"},
            "content_replacements": [
                {
                    "call_id": "call_search_1",
                    "tool_name": "tool_search",
                    "persisted": True,
                    "original_char_count": 16_384,
                    "model_char_count": 384,
                    "reference_id": "tr_123",
                    "replacement_reason": "persist_above_chars",
                }
            ],
            "tool_result_refs": [
                {
                    "reference_id": "tr_123",
                    "session_id": session_id,
                    "tool_name": "tool_search",
                    "call_id": "call_search_1",
                    "path": "/tmp/tool-results/tr_123.json",
                    "content_hash": "abc123",
                    "size_bytes": 2048,
                    "created_at": "2026-03-31T00:00:00+00:00",
                    "summary": "Discovered search results",
                    "preview": {"summary": "Discovered search results"},
                    "reference_kind": "json_ref",
                    "fetch_tool_name": "tool_result_fetch",
                }
            ],
        },
        created_at=datetime.now(timezone.utc),
    )

    async with tiered_memory_service._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_session_meta (session_id, user_id, title, updated_at)
            VALUES ($1, $2, '', NOW())
            ON CONFLICT (session_id) DO UPDATE SET
                user_id = EXCLUDED.user_id,
                updated_at = EXCLUDED.updated_at
            """,
            session_id,
            user_id,
        )

    await tiered_memory_service.store_digest(digest)
    restored = await tiered_memory_service.retrieve_latest_digest_for_session(
        session_id,
        user_id=user_id,
    )
    foreign = await tiered_memory_service.retrieve_latest_digest_for_session(
        session_id,
        user_id=f"user-{uuid.uuid4().hex[:8]}",
    )

    assert restored is not None
    assert restored.tool_runtime_state == digest.tool_runtime_state
    assert foreign is None
    await tiered_memory_service.delete_session(session_id, user_id=user_id)


@pytest.mark.asyncio
async def test_store_and_retrieve_attributed_interaction(
    memory_service: MemoryService,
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
        created_at=datetime.now(timezone.utc),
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


@pytest.mark.asyncio
async def test_retrieve_similar_round_trips_attributed_answer(
    memory_service: MemoryService,
):
    dim = get_settings().rag_embedding_dim
    memory_service._embedder = _FakeVoyageEmbedder(dim)

    unique_q = f"retrieve-similar-struct-{uuid.uuid4().hex}"
    other_sid = f"sim-{uuid.uuid4().hex[:12]}"
    exclude_sid = f"sim-exclude-{uuid.uuid4().hex[:12]}"
    interaction_id = str(uuid.uuid4())
    answer_fields = _attributed_answer_fields(
        run_id=interaction_id,
        session_id=other_sid,
        text="Similar attributed answer.",
    )

    interaction = Interaction(
        interaction_id=interaction_id,
        session_id=other_sid,
        query=unique_q,
        response_summary="sum",
        tools_used=["t1"],
        thinking_steps=[{"agent": "orchestrator", "action": "x"}],
        thinking_start_ms=123,
        success=True,
        created_at=datetime.now(timezone.utc),
        **answer_fields,
    )

    await memory_service.store_interaction(interaction)
    similar = await memory_service.retrieve_similar(
        unique_q,
        k=15,
        exclude_session_id=exclude_sid,
    )
    ours = next(
        (r for r in similar if r.interaction_id == interaction.interaction_id), None
    )
    assert ours is not None
    assert ours.document == interaction.document
    assert ours.attribution == interaction.attribution
    assert ours.response_summary == "Similar attributed answer."
    assert ours.thinking_steps == interaction.thinking_steps

    await memory_service.delete_session(other_sid)


@pytest.mark.asyncio
async def test_retrieve_context_keeps_answered_question_decisions(
    memory_service: MemoryService,
):
    dim = get_settings().rag_embedding_dim
    memory_service._embedder = _FakeVoyageEmbedder(dim)

    session_id = f"context-main-{uuid.uuid4().hex[:8]}"
    other_session_id = f"context-other-{uuid.uuid4().hex[:8]}"
    shared_query = f"context-shared-{uuid.uuid4().hex}"
    created_at = datetime.now(timezone.utc)

    await memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query=shared_query,
            response_summary="Runway is healthy.",
            tools_used=["quant_deep_scan"],
            interaction_kind="chat_turn",
            created_at=created_at,
            **_attributed_answer_fields(
                run_id=f"{session_id}-chat",
                session_id=session_id,
                text="Runway is healthy.",
            ),
        )
    )
    await memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query="Approved tool permission for ask_user_question.",
            response_summary=(
                "Confirmed Huabei and shopping category for the installment."
            ),
            tools_used=["ask_user_question"],
            interaction_kind="tool_permission_decision",
            interaction_metadata={
                "call_id": "call-ask-1",
                "tool_name": "ask_user_question",
                "decision": "allow",
                "approved": True,
            },
            tool_permissions=[
                {
                    "call_id": "call-ask-1",
                    "tool_name": "ask_user_question",
                    "decision": "allow",
                    "status": "allowed",
                    "arguments": {
                        "questions": [
                            {
                                "header": "账户",
                                "question": "扣款账户是花呗吗?",
                                "multiSelect": False,
                                "options": [
                                    {"label": "花呗", "description": ""},
                                    {"label": "招商信用卡", "description": ""},
                                ],
                            }
                        ],
                        "answers": {"扣款账户是花呗吗?": "花呗"},
                    },
                }
            ],
            created_at=created_at,
        )
    )
    await memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query="Approved tool permission for propose_transaction.",
            response_summary="Transaction recorded.",
            tools_used=["propose_transaction"],
            interaction_kind="tool_permission_decision",
            interaction_metadata={
                "call_id": "call-proposal-1",
                "tool_name": "propose_transaction",
                "decision": "allow",
                "approved": True,
            },
            created_at=created_at,
        )
    )
    await memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=other_session_id,
            query=shared_query,
            response_summary="Historical runway answer.",
            tools_used=["quant_deep_scan"],
            interaction_kind="chat_turn",
            created_at=created_at,
            **_attributed_answer_fields(
                run_id=f"{other_session_id}-chat",
                session_id=other_session_id,
                text="Historical runway answer.",
            ),
        )
    )
    await memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=other_session_id,
            query="Denied tool permission for propose_transaction.",
            response_summary="Permission denied.",
            tools_used=[],
            interaction_kind="tool_permission_decision",
            interaction_metadata={"call_id": "call-ask-2"},
            created_at=created_at,
        )
    )

    context = await memory_service.retrieve_context(
        session_id=session_id,
        query=shared_query,
        session_limit=10,
        similar_limit=10,
        similarity_threshold=0.0,
    )

    assert {
        interaction.interaction_kind for interaction in context.session_interactions
    } == {"chat_turn", "tool_permission_decision"}
    assert {interaction.query for interaction in context.session_interactions} == {
        shared_query,
        "Approved tool permission for ask_user_question.",
    }
    assert {
        interaction.response_summary for interaction in context.session_interactions
    } == {
        "Runway is healthy.",
        "Confirmed Huabei and shopping category for the installment.",
    }
    assert all(
        interaction.interaction_kind in {None, "chat_turn"}
        for interaction in context.similar_interactions
    )
    assert other_session_id in {
        interaction.session_id for interaction in context.similar_interactions
    }

    await memory_service.delete_session(session_id)
    await memory_service.delete_session(other_session_id)


@pytest.mark.asyncio
async def test_tiered_short_memory_counts_and_retrieves_only_chat_turns(
    tiered_memory_service: MemoryService,
):
    session_id = f"short-tiered-{uuid.uuid4().hex[:8]}"
    created_at = datetime.now(timezone.utc)

    await tiered_memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query="How is my runway now?",
            response_summary="Runway is healthy.",
            tools_used=["quant_deep_scan"],
            interaction_kind="chat_turn",
            created_at=created_at,
            **_attributed_answer_fields(
                run_id=f"{session_id}-chat",
                session_id=session_id,
                text="Runway is healthy.",
            ),
        )
    )
    await tiered_memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query="Approved tool permission for propose_transaction.",
            response_summary="Transaction recorded.",
            tools_used=["propose_transaction"],
            interaction_kind="tool_permission_decision",
            interaction_metadata={"call_id": "call-ask-1"},
            created_at=created_at,
        )
    )

    assert await tiered_memory_service.count_short_interactions(session_id) == 1
    short_interactions = await tiered_memory_service.retrieve_session_from_short(
        session_id,
        limit=10,
    )
    assert [interaction.interaction_kind for interaction in short_interactions] == [
        "chat_turn"
    ]
    assert [interaction.query for interaction in short_interactions] == [
        "How is my runway now?"
    ]

    await tiered_memory_service.delete_session(session_id)


@pytest.mark.asyncio
async def test_tiered_retrieve_context_keeps_answered_ask_user_question_decisions(
    tiered_memory_service: MemoryService,
):
    session_id = f"short-tiered-context-{uuid.uuid4().hex[:8]}"
    created_at = datetime.now(timezone.utc)

    await tiered_memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query="Create an installment for my Huabei account.",
            response_summary="Need more installment details.",
            tools_used=[],
            interaction_kind="chat_turn",
            created_at=created_at,
            **_attributed_answer_fields(
                run_id=f"{session_id}-chat",
                session_id=session_id,
                text="Need more installment details.",
            ),
        )
    )
    await tiered_memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query="Approved tool permission for ask_user_question.",
            response_summary="Confirmed Huabei as the account.",
            tools_used=["ask_user_question"],
            interaction_kind="tool_permission_decision",
            interaction_metadata={
                "call_id": "call-ask-ctx-1",
                "tool_name": "ask_user_question",
                "decision": "allow",
                "approved": True,
            },
            tool_permissions=[
                {
                    "call_id": "call-ask-ctx-1",
                    "tool_name": "ask_user_question",
                    "decision": "allow",
                    "status": "allowed",
                    "arguments": {
                        "questions": [
                            {
                                "header": "账户",
                                "question": "扣款账户是花呗吗?",
                                "multiSelect": False,
                                "options": [
                                    {"label": "花呗", "description": ""},
                                    {"label": "招商信用卡", "description": ""},
                                ],
                            }
                        ],
                        "answers": {"扣款账户是花呗吗?": "花呗"},
                    },
                }
            ],
            created_at=created_at,
        )
    )

    context = await tiered_memory_service.retrieve_context(
        session_id=session_id,
        query="索尼相机分期, 总额 3068.06",
        session_limit=10,
        similar_limit=0,
        similarity_threshold=0.0,
    )

    assert {
        interaction.interaction_kind for interaction in context.session_interactions
    } == {"chat_turn", "tool_permission_decision"}
    assert {interaction.query for interaction in context.session_interactions} == {
        "Create an installment for my Huabei account.",
        "Approved tool permission for ask_user_question.",
    }

    await tiered_memory_service.delete_session(session_id)


@pytest.mark.asyncio
async def test_active_session_history_stops_on_parent_cycle(
    memory_service: MemoryService,
):
    session_id = f"test-cycle-{uuid.uuid4().hex[:12]}"
    user_id = f"user-{uuid.uuid4().hex[:12]}"
    interaction_id = str(uuid.uuid4())

    await memory_service.store_interaction(
        Interaction(
            interaction_id=interaction_id,
            session_id=session_id,
            query="cycle q",
            response_summary="cycle answer",
            tools_used=[],
            interaction_metadata={"user_id": user_id},
            **_attributed_answer_fields(
                run_id=interaction_id,
                session_id=session_id,
                text="cycle answer",
            ),
        )
    )

    async with memory_service._connection() as conn:
        await conn.execute(
            """
            UPDATE rag_conversations
            SET parent_interaction_id = id
            WHERE id = $1 AND session_id = $2 AND user_id = $3
            """,
            interaction_id,
            session_id,
            user_id,
        )

    rows = await asyncio.wait_for(
        memory_service.get_active_session_history(session_id, limit=5, user_id=user_id),
        timeout=2,
    )

    assert [row.interaction_id for row in rows] == [interaction_id]
