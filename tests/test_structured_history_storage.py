"""
Persistence and session-history shape for structured interaction artifacts.

Requires PostgreSQL RAG (settings.rag_dsn) with pgvector; skipped when unreachable.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from vestry.application.services.analysis import AnalysisService
from vestry.config import get_settings
from vestry.infrastructure.rag.digest import SessionDigestService
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import Interaction, SessionDigest
from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeToolEnd, RuntimeToolStart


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


async def _rag_connect_or_skip() -> str:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    return dsn


@pytest.fixture
async def memory_service():
    dsn = await _rag_connect_or_skip()
    svc = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=False,
    )
    await svc.initialize()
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
async def test_session_digest_service_preserves_tool_runtime_state_through_compaction() -> None:
    older_state = {
        "discovered_tool_names": ["tool_search"],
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
        "discovered_tool_names": [],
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
        ),
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id="sess-compact-1",
            query="Find deferred tools",
            response_summary="Older step",
            tools_used=["tool_search"],
            interaction_metadata={"tool_runtime_state": older_state},
            created_at=datetime.now(timezone.utc),
        ),
    ]
    service = _StubSessionDigestService(memory_service=MagicMock())

    digest = await service._generate_digest("sess-compact-1", interactions)

    tool_runtime_state = getattr(digest, "tool_runtime_state", None)
    assert tool_runtime_state is not None
    assert tuple(tool_runtime_state["discovered_tool_names"]) == ("tool_search",)
    assert tool_runtime_state["permission_overrides"] == {"call-gated-1": "allow"}
    assert {record["call_id"] for record in tool_runtime_state["content_replacements"]} == {
        "call_scan_1",
        "call_search_1",
    }
    assert {reference["reference_id"] for reference in tool_runtime_state["tool_result_refs"]} == {
        "tr_123"
    }


@pytest.mark.asyncio
async def test_session_digest_service_captures_runtime_state_from_permission_continuations() -> None:
    chat_turn_state = {
        "discovered_tool_names": [],
        "permission_overrides": {},
        "content_replacements": [],
        "tool_result_refs": [],
    }
    permission_state = {
        "discovered_tool_names": ["tool_search"],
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
    assert tuple(digest.tool_runtime_state["discovered_tool_names"]) == ("tool_search",)
    assert digest.tool_runtime_state["permission_overrides"] == {"call-gated-1": "allow"}
    assert [reference["reference_id"] for reference in digest.tool_runtime_state["tool_result_refs"]] == [
        "tr_123"
    ]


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
            "discovered_tool_names": ["tool_search"],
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
async def test_store_and_retrieve_structured_interaction_fields(memory_service: MemoryService):
    session_id = f"test-struct-{uuid.uuid4().hex[:12]}"
    parts: list[dict[str, Any]] = [
        {"type": "text", "text": "Net worth is "},
        {"type": "ref", "fact_id": "fact_0001"},
    ]
    facts: list[dict[str, Any]] = [
        {
            "id": "fact_0001",
            "source": "quant",
            "kind": "metric",
            "label": "Net Worth",
            "display_value": "HKD 1",
            "fact_scope": "user_financial",
        }
    ]
    formulas = {"opportunity_cost": r"\frac{a}{b}"}
    formula_fact_ids = {"opportunity_cost": ["fact_0001"]}
    verified_claims = [
        {
            "fact_id": "fact_0001",
            "label": "Net Worth",
            "source": "quant",
            "display_value": "HKD 1",
            "numeric_value": 1.0,
            "unit": "HKD",
            "match_type": "exact",
            "confidence": 1.0,
            "tooltip": "Source: Quant | HKD 1",
        }
    ]

    interaction = Interaction(
        interaction_id=str(uuid.uuid4()),
        session_id=session_id,
        query="q-structured",
        response_summary="summary",
        tools_used=["quant_get_balance"],
        output_schema="general_advice",
        markdown="# legacy markdown mirror",
        markdown_compat="# compat markdown",
        source_urls=[],
        references=[{"id": 1, "source": "quant", "label": "Net Worth", "value": "HKD 1"}],
        thinking_steps=None,
        thinking_start_ms=None,
        formulas=formulas,
        parts=parts,
        document={"blocks": [], "kind": "ignored-legacy-shape"},
        facts=facts,
        verified_claims=verified_claims,
        formula_fact_ids=formula_fact_ids,
        stream_version="ndjson_v1",
        success=True,
        created_at=datetime.now(timezone.utc),
    )

    await memory_service.store_interaction(interaction)
    rows = await memory_service.retrieve_session_history(session_id, limit=5)
    assert len(rows) == 1
    got = rows[0]

    assert got.parts == parts
    assert got.document is None
    assert got.facts == facts
    assert got.verified_claims == verified_claims
    assert got.formulas == formulas
    assert got.formula_fact_ids == formula_fact_ids
    assert got.stream_version == "ndjson_v1"
    assert got.markdown_compat is None
    assert got.markdown == "# legacy markdown mirror"
    assert got.references is not None

    async with memory_service._connection() as conn:
        row = await conn.fetchrow(
            "SELECT parts, document, markdown_compat, verified_claims FROM rag_conversations WHERE id = $1",
            interaction.interaction_id,
        )
    assert row is not None
    stored_parts = json.loads(row["parts"]) if isinstance(row["parts"], str) else row["parts"]
    assert stored_parts == parts
    assert row["document"] is None
    assert row["markdown_compat"] is None
    stored_verified_claims = (
        json.loads(row["verified_claims"])
        if isinstance(row["verified_claims"], str)
        else row["verified_claims"]
    )
    assert stored_verified_claims == verified_claims

    deleted = await memory_service.delete_session(session_id)
    assert deleted >= 1


@pytest.mark.asyncio
async def test_retrieve_similar_round_trips_structured_fields(memory_service: MemoryService):
    """Similarity search must hydrate the same Interaction columns as session history."""
    dim = get_settings().rag_embedding_dim
    memory_service._embedder = lambda texts: [  # noqa: E731
        _deterministic_embedding(t, dim) for t in texts
    ]

    unique_q = f"retrieve-similar-struct-{uuid.uuid4().hex}"
    other_sid = f"sim-{uuid.uuid4().hex[:12]}"
    exclude_sid = f"sim-exclude-{uuid.uuid4().hex[:12]}"

    parts: list[dict[str, Any]] = [{"type": "text", "text": "Similar structured answer"}]
    facts: list[dict[str, Any]] = [{"id": "fact_0001", "label": "L"}]
    formulas = {"k": r"\alpha"}
    formula_fact_ids = {"k": ["fact_0001"]}
    verified_claims = [
        {
            "fact_id": "fact_0001",
            "label": "L",
            "source": "quant",
            "display_value": "1",
            "numeric_value": 1.0,
            "unit": None,
            "match_type": "exact",
            "confidence": 1.0,
            "tooltip": "Source: Quant | 1",
        }
    ]

    interaction = Interaction(
        interaction_id=str(uuid.uuid4()),
        session_id=other_sid,
        query=unique_q,
        response_summary="sum",
        tools_used=["t1"],
        output_schema="general_advice",
        markdown="# md",
        markdown_compat="# compat",
        source_urls=["https://example.com"],
        references=[{"id": 1, "source": "quant", "label": "L", "value": "1"}],
        thinking_steps=[{"agent": "orchestrator", "action": "x"}],
        thinking_start_ms=123,
        formulas=formulas,
        parts=parts,
        document={"blocks": [], "kind": "ignored"},
        facts=facts,
        verified_claims=verified_claims,
        formula_fact_ids=formula_fact_ids,
        stream_version="ndjson_v1",
        success=True,
        created_at=datetime.now(timezone.utc),
    )

    await memory_service.store_interaction(interaction)
    similar = await memory_service.retrieve_similar(
        unique_q,
        k=15,
        exclude_session_id=exclude_sid,
    )
    ours = next((r for r in similar if r.interaction_id == interaction.interaction_id), None)
    assert ours is not None
    assert ours.parts == parts
    assert ours.document is None
    assert ours.facts == facts
    assert ours.verified_claims == verified_claims
    assert ours.formulas == formulas
    assert ours.formula_fact_ids == formula_fact_ids
    assert ours.stream_version == "ndjson_v1"
    assert ours.markdown_compat is None
    assert ours.thinking_steps == interaction.thinking_steps
    assert ours.references == interaction.references

    await memory_service.delete_session(other_sid)


@pytest.mark.asyncio
async def test_retrieve_context_keeps_answered_ask_user_question_decisions_in_memory_context(
    memory_service: MemoryService,
):
    dim = get_settings().rag_embedding_dim
    memory_service._embedder = lambda texts: [  # noqa: E731
        _deterministic_embedding(t, dim) for t in texts
    ]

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
        )
    )
    await memory_service.store_interaction(
        Interaction(
            interaction_id=str(uuid.uuid4()),
            session_id=session_id,
            query="Approved tool permission for ask_user_question.",
            response_summary="Confirmed Huabei and shopping category for the installment.",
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
                                "question": "扣款账户是花呗吗？",
                                "multiSelect": False,
                                "options": [
                                    {"label": "花呗", "description": ""},
                                    {"label": "招商信用卡", "description": ""},
                                ],
                            }
                        ],
                        "answers": {"扣款账户是花呗吗？": "花呗"},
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
    assert {interaction.response_summary for interaction in context.session_interactions} == {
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
    assert [interaction.interaction_kind for interaction in short_interactions] == ["chat_turn"]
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
                                "question": "扣款账户是花呗吗？",
                                "multiSelect": False,
                                "options": [
                                    {"label": "花呗", "description": ""},
                                    {"label": "招商信用卡", "description": ""},
                                ],
                            }
                        ],
                        "answers": {"扣款账户是花呗吗？": "花呗"},
                    },
                }
            ],
            created_at=created_at,
        )
    )

    context = await tiered_memory_service.retrieve_context(
        session_id=session_id,
        query="索尼相机分期，总额 3068.06",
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
async def test_analysis_session_history_normalizes_legacy_and_structured_shapes():
    """Session history API should expose canonical structured parts only."""

    class _Pipe:
        async def get_session_history(
            self,
            session_id: str,
            limit: int = 50,
            *,
            user_id: str | None = None,
        ) -> list[dict]:
            del session_id, limit, user_id
            return [
                {
                    "id": "legacy-1",
                    "query": "old",
                    "success": False,
                    "response_summary": "s",
                    "tools_used": [],
                    "output_schema": "general_advice",
                    "markdown": "## Old answer",
                    "source_urls": [],
                    "thinking_steps": None,
                    "thinking_start_ms": None,
                    "references": [{"id": 1, "label": "x", "value": "1", "source": "quant"}],
                    "formulas": None,
                    "document": {
                        "blocks": [
                            {
                                "type": "heading",
                                "parts": [{"kind": "text", "text": "Old answer"}],
                            }
                        ]
                    },
                    "created_at": "2024-01-01T00:00:00+00:00",
                },
                {
                    "id": "new-1",
                    "query": "new",
                    "success": True,
                    "interaction_kind": "tool_permission_decision",
                    "interaction_metadata": {
                        "call_id": "call-ask-1",
                        "tool_name": "propose_transaction",
                        "decision": "allow",
                        "approved": True,
                    },
                    "response_summary": "s2",
                    "tools_used": ["t"],
                    "output_schema": "general_advice",
                    "markdown": None,
                    "source_urls": [],
                    "thinking_steps": None,
                    "thinking_start_ms": None,
                    "references": [],
                    "formulas": {"k": "v"},
                    "parts": [
                        {"type": "text", "text": "Review below."},
                        {"type": "artifact_ref", "artifact_id": "travel-table"},
                        {"type": "proposal_ref", "group_id": "proposal-group-1"},
                        {"type": "text", "text": "Continue after approval."},
                    ],
                    "facts": [{"id": "fact_0001", "label": "L"}],
                    "verified_claims": [
                        {
                            "fact_id": "fact_0001",
                            "label": "L",
                            "source": "quant",
                            "display_value": "1",
                            "numeric_value": 1.0,
                            "unit": None,
                            "match_type": "exact",
                            "confidence": 1.0,
                            "tooltip": "Source: Quant | 1",
                        }
                    ],
                    "tool_permissions": [
                        {
                            "call_id": "call-ask-1",
                            "tool_name": "propose_transaction",
                            "arguments": {"amount": 88.2},
                            "decision": "ask",
                            "status": "pending",
                            "reason": "Approval required.",
                            "matched_rule": "requires-user-interaction",
                        }
                    ],
                    "formula_fact_ids": {"k": ["fact_0001"]},
                    "stream_version": "ndjson_v1",
                    "markdown_compat": "## Structured answer",
                    "created_at": "2025-01-01T00:00:00+00:00",
                },
            ]

    svc = AnalysisService(history_service=_Pipe())  # type: ignore[arg-type]
    hist = await svc.get_session_history("mixed-session", limit=10)

    assert len(hist) == 2
    legacy = hist[0]
    assert legacy["parts"] == [{"type": "text", "text": "## Old answer"}]
    assert legacy["facts"] == []
    assert legacy["formula_fact_ids"] == {}
    assert legacy["success"] is False
    assert "document" not in legacy
    assert "stream_version" not in legacy
    assert "markdown_compat" not in legacy
    assert "display_markdown" not in legacy

    new = hist[1]
    assert new["parts"] == [
        {"type": "text", "text": "Review below."},
        {"type": "artifact_ref", "artifact_id": "travel-table"},
        {"type": "proposal_ref", "group_id": "proposal-group-1"},
        {"type": "text", "text": "Continue after approval."},
    ]
    assert new["facts"] == [{"id": "fact_0001", "label": "L"}]
    assert new["verified_claims"] == [
        {
            "fact_id": "fact_0001",
            "label": "L",
            "source": "quant",
            "display_value": "1",
            "numeric_value": 1.0,
            "unit": None,
            "match_type": "exact",
            "confidence": 1.0,
            "tooltip": "Source: Quant | 1",
        }
    ]
    assert new["formula_fact_ids"] == {"k": ["fact_0001"]}
    assert new["tool_permissions"] == [
        {
            "call_id": "call-ask-1",
            "tool_name": "propose_transaction",
            "arguments": {"amount": 88.2},
            "decision": "ask",
            "status": "pending",
            "reason": "Approval required.",
            "matched_rule": "requires-user-interaction",
        }
    ]
    assert new["interaction_kind"] == "tool_permission_decision"
    assert new["interaction_metadata"] == {
        "call_id": "call-ask-1",
        "tool_name": "propose_transaction",
        "decision": "allow",
        "approved": True,
    }
    assert new["success"] is True
    assert "document" not in new
    assert new["stream_version"] == "ndjson_v1"
    assert "markdown_compat" not in new
    assert "display_markdown" not in new


def test_memory_canonical_parts_preserve_inline_surface_references() -> None:
    parts = MemoryService._parts_list_from_jsonb(
        [
            {"type": "text", "text": "Review below."},
            {"type": "artifact_ref", "artifact_id": "travel-table"},
            {"type": "proposal_ref", "group_id": "proposal-group-1"},
            {"type": "text", "text": "Continue after approval."},
        ]
    )

    assert parts == [
        {"type": "text", "text": "Review below."},
        {"type": "artifact_ref", "artifact_id": "travel-table"},
        {"type": "proposal_ref", "group_id": "proposal-group-1"},
        {"type": "text", "text": "Continue after approval."},
    ]


@pytest.mark.asyncio
async def test_analysis_session_history_filters_legacy_placeholder_runway_facts() -> None:
    class _Pipe:
        async def get_session_history(
            self,
            session_id: str,
            limit: int = 50,
            *,
            user_id: str | None = None,
        ) -> list[dict]:
            del session_id, limit, user_id
            return [
                {
                    "id": "old-runway",
                    "query": "详细全面地分析一下我这两个月的收支情况和我的经济情况",
                    "response_summary": "s",
                    "tools_used": ["quant_deep_scan", "quant_get_cashflow", "quant_get_balance"],
                    "output_schema": "general_advice",
                    "markdown": None,
                    "source_urls": [],
                    "thinking_steps": [
                        {
                            "kind": "tool_end",
                            "tool_name": "quant_deep_scan",
                            "evidence": [
                                {
                                    "id": "q_006",
                                    "label": "Runway",
                                    "tool_name": "quant_deep_scan",
                                    "field_path": "metrics.survival_runway.months",
                                    "numeric_value": 6.7,
                                    "display_value": "6.7个月",
                                }
                            ],
                        },
                        {
                            "kind": "tool_end",
                            "tool_name": "quant_get_cashflow",
                            "evidence": [
                                {
                                    "id": "q_028",
                                    "label": "Runway",
                                    "tool_name": "quant_get_cashflow",
                                    "field_path": "metrics.survival_runway.months",
                                    "numeric_value": 0.0,
                                    "display_value": "0.0个月",
                                }
                            ],
                        },
                        {
                            "kind": "tool_end",
                            "tool_name": "quant_get_balance",
                            "evidence": [
                                {
                                    "id": "q_071",
                                    "label": "Runway",
                                    "tool_name": "quant_get_balance",
                                    "field_path": "metrics.survival_runway.months",
                                    "numeric_value": 0.0,
                                    "display_value": "0.0个月",
                                }
                            ],
                        },
                    ],
                    "thinking_start_ms": None,
                    "references": [],
                    "formulas": {},
                    "parts": [{"type": "text", "text": "Runway is "}, {"type": "ref", "fact_id": "q_006"}],
                    "facts": [
                        {
                            "id": "q_006",
                            "label": "Runway",
                            "tool_name": "quant_deep_scan",
                            "field_path": "metrics.survival_runway.months",
                            "numeric_value": 6.7,
                            "display_value": "6.7个月",
                        },
                        {
                            "id": "q_028",
                            "label": "Runway",
                            "tool_name": "quant_get_cashflow",
                            "field_path": "metrics.survival_runway.months",
                            "numeric_value": 0.0,
                            "display_value": "0.0个月",
                        },
                        {
                            "id": "q_071",
                            "label": "Runway",
                            "tool_name": "quant_get_balance",
                            "field_path": "metrics.survival_runway.months",
                            "numeric_value": 0.0,
                            "display_value": "0.0个月",
                        },
                    ],
                    "formula_fact_ids": {},
                    "created_at": "2025-01-01T00:00:00+00:00",
                }
            ]

    svc = AnalysisService(history_service=_Pipe())  # type: ignore[arg-type]
    hist = await svc.get_session_history("old-runway-session", limit=10)

    assert len(hist) == 1
    item = hist[0]
    assert [fact["id"] for fact in item["facts"]] == ["q_006"]
    tool_end_steps = [step for step in item["thinking_steps"] if step.get("kind") == "tool_end"]
    assert tool_end_steps[0]["evidence"][0]["id"] == "q_006"
    assert tool_end_steps[1]["evidence"] == []
    assert tool_end_steps[2]["evidence"] == []


@pytest.mark.asyncio
async def test_pipeline_get_session_history_includes_structured_fields_from_interaction():
    from vestry.application.services.pipeline import PipelineService

    mem = AsyncMock()
    mem.retrieve_session_history = AsyncMock(
        return_value=[
            Interaction(
                interaction_id="i1",
                session_id="s1",
                query="q",
                response_summary="sum",
                tools_used=[],
                parts=[{"type": "text", "text": "sum"}],
                document={"x": 1},
                facts=[{"id": "f1"}],
                verified_claims=[
                    {
                        "fact_id": "f1",
                        "label": "Runway",
                        "source": "calc",
                        "display_value": "7.5 months",
                        "numeric_value": 7.5,
                        "unit": "months",
                        "match_type": "exact",
                        "confidence": 1.0,
                        "tooltip": "Source: Calc | 7.5 months",
                    }
                ],
                formulas={"a": "b"},
                formula_fact_ids={"a": ["f1"]},
                interaction_metadata={
                    "artifacts": [
                        {
                            "artifact_id": "travel_table",
                            "kind": "table",
                            "title": "Travel budget affordability",
                            "mime_type": "application/vnd.vestry.table+json",
                            "data": {"columns": [], "rows": []},
                            "provenance_ids": [],
                            "metadata": {"inline": True},
                        }
                    ]
                },
                stream_version="ndjson_v1",
                markdown_compat="mc",
                markdown="m",
                references=[],
                created_at=datetime.now(timezone.utc),
            )
        ]
    )
    pipe = PipelineService(
        orchestrator=AsyncMock(),
        guardian_agent=AsyncMock(),
        memory_service=mem,
    )
    out = await pipe.get_session_history("s1", limit=5)
    assert len(out) == 1
    row = out[0]
    assert row["parts"] == [{"type": "text", "text": "sum"}]
    assert row["artifacts"] == [
        {
            "artifact_id": "travel_table",
            "kind": "table",
            "title": "Travel budget affordability",
            "mime_type": "application/vnd.vestry.table+json",
            "data": {"columns": [], "rows": []},
            "provenance_ids": [],
            "metadata": {"inline": True},
        }
    ]
    assert row["facts"] == [{"id": "f1"}]
    assert row["verified_claims"] == [
        {
            "fact_id": "f1",
            "label": "Runway",
            "source": "calc",
            "display_value": "7.5 months",
            "numeric_value": 7.5,
            "unit": "months",
            "match_type": "exact",
            "confidence": 1.0,
            "tooltip": "Source: Calc | 7.5 months",
        }
    ]
    assert row["formulas"] == {"a": "b"}
    assert row["formula_fact_ids"] == {"a": ["f1"]}
    assert "document" not in row
    assert "stream_version" not in row
    assert "markdown_compat" not in row


@pytest.mark.asyncio
async def test_retrieve_session_history_backfills_legacy_document_into_parts(memory_service: MemoryService):
    session_id = f"test-backfill-{uuid.uuid4().hex[:12]}"
    interaction_id = str(uuid.uuid4())
    document = {
        "blocks": [
            {"type": "heading", "parts": [{"kind": "text", "text": "Legacy heading"}]},
            {
                "type": "bullet_item",
                "parts": [
                    {"kind": "text", "text": "Legacy answer "},
                    {"kind": "fact_ref", "fact_id": "fact_0001"},
                ],
            },
        ]
    }

    async with memory_service._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_conversations
            (id, session_id, user_id, query, response_summary, tools_used,
             output_schema,
             markdown, source_urls, thinking_steps, thinking_start_ms,
             approvals, "references", formulas, parts, document, facts,
             formula_fact_ids,
             stream_version, markdown_compat, embedding, success, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, NULL, $8, NULL, NULL,
                    NULL, NULL, NULL, NULL, $9::jsonb, NULL, NULL, NULL,
                    NULL, NULL, TRUE, NOW())
            """,
            interaction_id,
            session_id,
            memory_service._default_user_id,
            "legacy q",
            "legacy summary",
            [],
            "general_advice",
            [],
            json.dumps(document),
        )

    rows = await memory_service.retrieve_session_history(session_id, limit=5)
    assert len(rows) == 1
    assert rows[0].parts == [
        {"type": "text", "text": "## Legacy heading\n\n- Legacy answer "},
        {"type": "ref", "fact_id": "fact_0001"},
    ]

    async with memory_service._connection() as conn:
        row = await conn.fetchrow(
            "SELECT parts FROM rag_conversations WHERE id = $1",
            interaction_id,
        )
    assert row is not None
    stored_parts = json.loads(row["parts"]) if isinstance(row["parts"], str) else row["parts"]
    assert stored_parts == rows[0].parts


@pytest.mark.asyncio
async def test_active_session_history_stops_on_parent_cycle(memory_service: MemoryService):
    session_id = f"test-cycle-{uuid.uuid4().hex[:12]}"
    user_id = f"user-{uuid.uuid4().hex[:12]}"
    interaction_id = str(uuid.uuid4())

    async with memory_service._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_conversations
            (id, session_id, query, response_summary, tools_used, output_schema,
             parent_interaction_id, user_id, embedding, success, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $1, $7, NULL, TRUE, NOW())
            """,
            interaction_id,
            session_id,
            "cycle q",
            "cycle answer",
            [],
            "general_advice",
            user_id,
        )
        await conn.execute(
            """
            INSERT INTO rag_session_meta
            (session_id, user_id, title, active_tip_interaction_id, updated_at)
            VALUES ($1, $2, $3, $4, NOW())
            """,
            session_id,
            user_id,
            "Cycle test",
            interaction_id,
        )

    rows = await asyncio.wait_for(
        memory_service.get_active_session_history(session_id, limit=5, user_id=user_id),
        timeout=2,
    )

    assert [row.interaction_id for row in rows] == [interaction_id]


def _parse_sse_frame(frame: str) -> tuple[str, dict[str, Any]]:
    lines = [line for line in frame.split("\n") if line]
    assert len(lines) == 2
    assert lines[0].startswith("event: ")
    assert lines[1].startswith("data: ")
    return lines[0].removeprefix("event: "), json.loads(lines[1][len("data: ") :])


def _last_sse_event(frames: list[str], event_name: str) -> dict[str, Any]:
    parsed = [_parse_sse_frame(frame) for frame in frames]
    matches = [payload for event, payload in parsed if event == event_name]
    assert matches, f"expected at least one {event_name!r} SSE event"
    return matches[-1]


@pytest.mark.asyncio
async def test_deep_scan_sse_terminal_done_contract_critical_health():
    from vestry.application.services.pipeline import PipelineService
    from vestry.domain.health import DataHealthReport

    class _EventOrchestrator:
        async def close(self) -> None:
            return None

        async def run(self, *args, **kwargs):
            yield RuntimeToolStart(call_id="call_1", tool_name="quant_deep_scan", is_native=False)
            yield RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_deep_scan",
                is_native=False,
                summary="No data available",
                output={"health": dataclasses.asdict(DataHealthReport.unavailable(failed_sources=["ledger_sql"]))},
                duration_ms=10,
                facts=[],
            )
            yield RuntimeCompleted(
                response_id="resp_health",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    orchestrator = _EventOrchestrator()
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))

    frames = [ln async for ln in service.deep_scan_sse(query="q", session_id="s-critical")]
    chunk = _last_sse_event(frames, "done")
    expected = (
        "## Data unavailable\n\n"
        "We could not access required data sources for this analysis.\n\n"
        "Failed sources: ledger_sql.\n\n"
        "Action: check_connection."
    )
    assert "stream_version" not in chunk
    assert "markdown_compat" not in chunk
    assert chunk["facts"] == []
    assert chunk["formulas"] == {}
    assert chunk["formula_fact_ids"] == {}
    assert chunk["parts"] == [
        {
            "type": "text",
            "text": expected,
        }
    ]


@pytest.mark.asyncio
async def test_deep_scan_sse_terminal_done_contract_onboarding():
    from vestry.application.services.pipeline import PipelineService
    from vestry.domain.health import DataHealthReport

    class _EventOrchestrator:
        async def close(self) -> None:
            return None

        async def run(self, *args, **kwargs):
            yield RuntimeToolStart(call_id="call_1", tool_name="quant_deep_scan", is_native=False)
            yield RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_deep_scan",
                is_native=False,
                summary="Onboarding required",
                output={"health": dataclasses.asdict(DataHealthReport.empty())},
                duration_ms=10,
                facts=[],
            )
            yield RuntimeCompleted(
                response_id="resp_onboard",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    orchestrator = _EventOrchestrator()
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))

    frames = [ln async for ln in service.deep_scan_sse(query="q", session_id="s-onboard")]
    chunk = _last_sse_event(frames, "done")
    expected = (
        "## No financial data yet\n\n"
        "Connect your accounts or import transactions to get started.\n\n"
        "Action: import_transactions."
    )
    assert "stream_version" not in chunk
    assert "markdown_compat" not in chunk
    assert chunk["facts"] == []
    assert chunk["formulas"] == {}
    assert chunk["formula_fact_ids"] == {}
    assert chunk["parts"] == [
        {
            "type": "text",
            "text": expected,
        }
    ]


@pytest.mark.asyncio
async def test_deep_scan_sse_terminal_error_contract_pipeline_exception():
    from vestry.application.services.pipeline import PipelineService

    class _FailingOrchestrator:
        async def close(self) -> None:
            return None

        async def run(self, *args, **kwargs):
            raise RuntimeError("boom")
            yield  # pragma: no cover

    orchestrator = _FailingOrchestrator()
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))

    frames = [ln async for ln in service.deep_scan_sse(query="q", session_id="s-err")]
    chunk = _last_sse_event(frames, "error")
    assert chunk["code"] == "PIPELINE_FAILURE"
    assert chunk["recoverable"] is True
    assert "## Data unavailable" in chunk["detail"]


@pytest.mark.asyncio
async def test_deep_scan_sse_reuses_interaction_id_for_store_and_entity_extraction():
    from vestry.application.services.pipeline import PipelineService
    from vestry.infrastructure.rag.models import MemoryContext

    class _EventOrchestrator:
        async def close(self) -> None:
            return None

        async def run(self, *args, **kwargs):
            yield RuntimeToolStart(call_id="call_1", tool_name="quant_get_balance", is_native=False)
            yield RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_get_balance",
                is_native=False,
                summary="Loaded current balance snapshot",
                output={"balance": {"net_worth": 100}},
                duration_ms=10,
                facts=[],
            )
            yield RuntimeCompleted(
                response_id="resp_ok",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    orchestrator = _EventOrchestrator()
    mem = MagicMock()
    mem.retrieve_context = AsyncMock(return_value=MemoryContext())
    mem.store_interaction = AsyncMock()
    entity_extractor = MagicMock()
    entity_extractor.extract_from_pipeline_result = AsyncMock(return_value=[])

    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=mem,
        entity_extractor=entity_extractor,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    _ = [ln async for ln in service.deep_scan_sse(query="q", session_id="s-provenance")]

    mem.store_interaction.assert_awaited_once()
    stored = mem.store_interaction.await_args.args[0]
    ext_kw = entity_extractor.extract_from_pipeline_result.await_args.kwargs
    assert stored.interaction_id == ext_kw["interaction_id"]
