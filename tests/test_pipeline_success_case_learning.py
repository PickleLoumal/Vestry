"""
Unit tests for success-case learning in PipelineService.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.application.services.pipeline import PipelineService
from vestry.domain.health import DataHealthReport
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord


class _MockStrategist:
    async def synthesize_stream(self, **_kwargs):
        yield "hello"

    async def close(self):
        return None


def _make_service(*, rag_store=None) -> PipelineService:
    return PipelineService(
        orchestrator=MagicMock(),
        guardian_agent=MagicMock(),
        strategist_agent=_MockStrategist(),
        memory_service=None,
        rag_store=rag_store,
    )


@pytest.mark.asyncio
async def test_store_success_case_skips_when_confidence_below_threshold():
    rag_store = SimpleNamespace(upsert=AsyncMock())
    service = _make_service(rag_store=rag_store)

    await service._store_success_case(
        session_id="sess-1",
        query="test query",
        output_schema="general_advice",
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=True)],
        confidence=0.79,
    )

    rag_store.upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_store_success_case_persists_only_successful_tools():
    rag_store = SimpleNamespace(upsert=AsyncMock())
    service = _make_service(rag_store=rag_store)

    await service._store_success_case(
        session_id="session-abc",
        query="how is my net worth",
        output_schema="general_advice",
        tool_calls=[
            ToolCallRecord(name="scout_web_search", ok=True),
            ToolCallRecord(name="quant_get_balance", ok=False, error="timeout"),
        ],
        confidence=1.0,
    )

    rag_store.upsert.assert_awaited_once()
    kwargs = rag_store.upsert.await_args.kwargs

    assert kwargs["collection_name"] == "success_cases"
    assert len(kwargs["documents"]) == 1
    assert "Tools: scout_web_search" in kwargs["documents"][0]
    assert kwargs["metadatas"][0]["tools_used"] == ["scout_web_search"]
    assert kwargs["metadatas"][0]["confidence"] == 1.0


@pytest.mark.asyncio
async def test_store_success_case_skips_when_no_successful_tools():
    rag_store = SimpleNamespace(upsert=AsyncMock())
    service = _make_service(rag_store=rag_store)

    await service._store_success_case(
        session_id="sess-1",
        query="test query",
        output_schema="general_advice",
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=False, error="down")],
        confidence=1.0,
    )

    rag_store.upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_deep_scan_stream_uses_full_confidence_when_health_is_healthy():
    result = OrchestrationResult(
        output_schema="general_advice",
        quant_report=None,
        scout_payload={"source_urls": []},
        health=DataHealthReport.healthy(),
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=True)],
        reasoning="test",
        cfo_knowledge=[],
    )
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=result))
    rag_store = SimpleNamespace(upsert=AsyncMock())

    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        strategist_agent=_MockStrategist(),
        memory_service=None,
        rag_store=rag_store,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    _ = [line async for line in service.deep_scan_stream(query="q", session_id="s1")]

    service._store_success_case.assert_awaited_once()
    kwargs = service._store_success_case.await_args.kwargs
    assert kwargs["confidence"] == 1.0


@pytest.mark.asyncio
async def test_deep_scan_stream_uses_partial_confidence_for_non_healthy_status():
    result = OrchestrationResult(
        output_schema="general_advice",
        quant_report=None,
        scout_payload={"source_urls": []},
        health=DataHealthReport.partial(available=["firefly_sql"], failed=["market_data"]),
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=True)],
        reasoning="test",
        cfo_knowledge=[],
    )
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=result))
    rag_store = SimpleNamespace(upsert=AsyncMock())

    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        strategist_agent=_MockStrategist(),
        memory_service=None,
        rag_store=rag_store,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    _ = [line async for line in service.deep_scan_stream(query="q", session_id="s1")]

    service._store_success_case.assert_awaited_once()
    kwargs = service._store_success_case.await_args.kwargs
    assert kwargs["confidence"] == 0.85
