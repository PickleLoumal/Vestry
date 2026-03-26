"""
Persistence and session-history shape for structured interaction artifacts.

Requires PostgreSQL RAG (settings.rag_dsn) with pgvector; skipped when unreachable.
"""

from __future__ import annotations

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
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import Interaction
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


@pytest.mark.asyncio
async def test_store_and_retrieve_structured_interaction_fields(memory_service: MemoryService):
    session_id = f"test-struct-{uuid.uuid4().hex[:12]}"
    doc: dict[str, Any] = {"blocks": [], "kind": "stub"}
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
        document=doc,
        facts=facts,
        formula_fact_ids=formula_fact_ids,
        stream_version="ndjson_v1",
        success=True,
        created_at=datetime.now(timezone.utc),
    )

    await memory_service.store_interaction(interaction)
    rows = await memory_service.retrieve_session_history(session_id, limit=5)
    assert len(rows) == 1
    got = rows[0]

    assert got.document == doc
    assert got.facts == facts
    assert got.formulas == formulas
    assert got.formula_fact_ids == formula_fact_ids
    assert got.stream_version == "ndjson_v1"
    assert got.markdown_compat == "# compat markdown"
    assert got.markdown == "# legacy markdown mirror"
    assert got.references is not None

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

    doc: dict[str, Any] = {"blocks": [], "kind": "similar"}
    facts: list[dict[str, Any]] = [{"id": "fact_0001", "label": "L"}]
    formulas = {"k": r"\alpha"}
    formula_fact_ids = {"k": ["fact_0001"]}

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
        document=doc,
        facts=facts,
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
    assert ours.document == doc
    assert ours.facts == facts
    assert ours.formulas == formulas
    assert ours.formula_fact_ids == formula_fact_ids
    assert ours.stream_version == "ndjson_v1"
    assert ours.markdown_compat == "# compat"
    assert ours.thinking_steps == interaction.thinking_steps
    assert ours.references == interaction.references

    await memory_service.delete_session(other_sid)


@pytest.mark.asyncio
async def test_analysis_session_history_normalizes_legacy_and_structured_shapes():
    """Stable keys: empty facts / formula_fact_ids for legacy; display_markdown fallback."""

    class _Pipe:
        async def get_session_history(self, session_id: str, limit: int = 50) -> list[dict]:
            return [
                {
                    "id": "legacy-1",
                    "query": "old",
                    "response_summary": "s",
                    "tools_used": [],
                    "output_schema": "general_advice",
                    "markdown": "## Old answer",
                    "source_urls": [],
                    "thinking_steps": None,
                    "thinking_start_ms": None,
                    "references": [{"id": 1, "label": "x", "value": "1", "source": "quant"}],
                    "formulas": None,
                    "created_at": "2024-01-01T00:00:00+00:00",
                },
                {
                    "id": "new-1",
                    "query": "new",
                    "response_summary": "s2",
                    "tools_used": ["t"],
                    "output_schema": "general_advice",
                    "markdown": None,
                    "source_urls": [],
                    "thinking_steps": None,
                    "thinking_start_ms": None,
                    "references": [],
                    "formulas": {"k": "v"},
                    "document": {"blocks": []},
                    "facts": [{"id": "fact_0001", "label": "L"}],
                    "formula_fact_ids": {"k": ["fact_0001"]},
                    "stream_version": "ndjson_v1",
                    "markdown_compat": "## Structured answer",
                    "created_at": "2025-01-01T00:00:00+00:00",
                },
            ]

    svc = AnalysisService(pipeline_service=_Pipe())  # type: ignore[arg-type]
    hist = await svc.get_session_history("mixed-session", limit=10)

    assert len(hist) == 2
    legacy = hist[0]
    assert legacy["facts"] == []
    assert legacy["formula_fact_ids"] == {}
    assert legacy["document"] is None
    assert legacy["stream_version"] is None
    assert legacy["markdown_compat"] is None
    assert legacy["display_markdown"] == "## Old answer"

    new = hist[1]
    assert new["facts"] == [{"id": "fact_0001", "label": "L"}]
    assert new["formula_fact_ids"] == {"k": ["fact_0001"]}
    assert new["document"] == {"blocks": []}
    assert new["stream_version"] == "ndjson_v1"
    assert new["display_markdown"] == "## Structured answer"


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
                document={"x": 1},
                facts=[{"id": "f1"}],
                formulas={"a": "b"},
                formula_fact_ids={"a": ["f1"]},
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
    assert row["document"] == {"x": 1}
    assert row["facts"] == [{"id": "f1"}]
    assert row["formulas"] == {"a": "b"}
    assert row["formula_fact_ids"] == {"a": ["f1"]}
    assert row["stream_version"] == "ndjson_v1"
    assert row["markdown_compat"] == "mc"


def _last_result_chunk(lines: list[str]) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") == "result":
            results.append(obj)
    assert results, "expected at least one ResultChunk in stream"
    return results[-1]


@pytest.mark.asyncio
async def test_deep_scan_stream_terminal_result_chunk_contract_critical_health():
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
                output={"health": DataHealthReport.unavailable(failed_sources=["ledger_sql"]).model_dump(mode="json")},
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

    lines = [ln async for ln in service.deep_scan_stream(query="q", session_id="s-critical")]
    chunk = _last_result_chunk(lines)
    assert chunk["stream_version"] == "ndjson_v2"
    assert chunk["markdown_compat"] == chunk["markdown"]
    assert chunk["facts"] == []
    assert chunk["formulas"] == {}
    assert chunk["formula_fact_ids"] == {}
    assert chunk["references"] == []


@pytest.mark.asyncio
async def test_deep_scan_stream_terminal_result_chunk_contract_onboarding():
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
                output={"health": DataHealthReport.empty().model_dump(mode="json")},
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

    lines = [ln async for ln in service.deep_scan_stream(query="q", session_id="s-onboard")]
    chunk = _last_result_chunk(lines)
    assert chunk["stream_version"] == "ndjson_v2"
    assert chunk["markdown_compat"] == chunk["markdown"]
    assert chunk["facts"] == []
    assert chunk["formulas"] == {}
    assert chunk["formula_fact_ids"] == {}


@pytest.mark.asyncio
async def test_deep_scan_stream_terminal_result_chunk_contract_pipeline_exception():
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

    lines = [ln async for ln in service.deep_scan_stream(query="q", session_id="s-err")]
    chunk = _last_result_chunk(lines)
    assert chunk["stream_version"] == "ndjson_v2"
    assert chunk["markdown_compat"] == chunk["markdown"]
    assert chunk["facts"] == []
    assert chunk["formulas"] == {}
    assert chunk["formula_fact_ids"] == {}


@pytest.mark.asyncio
async def test_deep_scan_stream_reuses_interaction_id_for_store_and_entity_extraction():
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
    mem.store_verification_context = AsyncMock()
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

    _ = [ln async for ln in service.deep_scan_stream(query="q", session_id="s-provenance")]

    mem.store_interaction.assert_awaited_once()
    stored = mem.store_interaction.await_args.args[0]
    ext_kw = entity_extractor.extract_from_pipeline_result.await_args.kwargs
    assert stored.interaction_id == ext_kw["interaction_id"]
