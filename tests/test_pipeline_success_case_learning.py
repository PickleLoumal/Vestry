"""
Unit tests for success-case learning in PipelineService.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.application.services.pipeline import PipelineService
from vestry.domain.health import DataHealthReport
from vestry.orchestrator.models import ToolCallRecord
from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeToolEnd, RuntimeToolStart


class _EventOrchestrator:
    def __init__(self, events: list[object]) -> None:
        self._events = events

    async def close(self) -> None:
        return None

    async def run(self, *args, **kwargs):
        for event in self._events:
            yield event


def _make_service(*, rag_store=None) -> PipelineService:
    return PipelineService(
        orchestrator=MagicMock(),
        guardian_agent=MagicMock(),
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
    orchestrator = _EventOrchestrator(
        [
            RuntimeToolStart(call_id="call_1", tool_name="quant_get_balance", is_native=False),
            RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_get_balance",
                is_native=False,
                summary="Loaded current balance snapshot",
                output={"health": dataclasses.asdict(DataHealthReport.healthy())},
                duration_ms=12,
                facts=[],
            ),
            RuntimeCompleted(
                response_id="resp_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            ),
        ]
    )
    rag_store = SimpleNamespace(upsert=AsyncMock())

    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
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
    orchestrator = _EventOrchestrator(
        [
            RuntimeToolStart(call_id="call_1", tool_name="quant_get_balance", is_native=False),
            RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_get_balance",
                is_native=False,
                summary="Loaded current balance snapshot",
                output={
                    "health": dataclasses.asdict(
                        DataHealthReport.partial(
                            available=["ledger_db"],
                            failed=["market_data"],
                        )
                    )
                },
                duration_ms=12,
                facts=[],
            ),
            RuntimeCompleted(
                response_id="resp_2",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            ),
        ]
    )
    rag_store = SimpleNamespace(upsert=AsyncMock())

    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=None,
        rag_store=rag_store,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    _ = [line async for line in service.deep_scan_stream(query="q", session_id="s1")]

    service._store_success_case.assert_awaited_once()
    kwargs = service._store_success_case.await_args.kwargs
    assert kwargs["confidence"] == 0.85
