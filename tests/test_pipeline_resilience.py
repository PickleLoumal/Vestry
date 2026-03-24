"""Pipeline resilience regressions for the flat parts + done-event stream."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.application.services.pipeline import PipelineService
from vestry.domain.health import DataHealthReport
from vestry.infrastructure.clients.llm import TextDelta, ToolCallDelta
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord


def _parse_sse_frame(frame: str) -> tuple[str, dict[str, object]]:
    lines = [line for line in frame.split("\n") if line]
    assert len(lines) == 2
    assert lines[0].startswith("event: ")
    assert lines[1].startswith("data: ")
    return lines[0].removeprefix("event: "), json.loads(lines[1][len("data: ") :])


class _MarkdownFallbackStrategist:
    async def synthesize_stream(self, **kwargs):
        if kwargs.get("markdown_compat"):
            yield "Local evidence only."
            return
        yield TextDelta(text="Runway is ")
        yield ToolCallDelta(
            id="call_missing",
            name="cite_fact",
            arguments='{"fact_id":"fact_missing"}',
        )

    async def close(self) -> None:
        return None


def _empty_memory_context() -> SimpleNamespace:
    return SimpleNamespace(
        is_empty=True,
        total_interactions=0,
        session_interactions=[],
        similar_interactions=[],
    )


def _healthy_result() -> OrchestrationResult:
    return OrchestrationResult(
        output_schema="general_advice",
        quant_report=None,
        scout_payload={"source_urls": []},
        health=DataHealthReport.healthy(),
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=True)],
        reasoning="ok",
        cfo_knowledge=[],
    )


def _build_service(*, orchestrator: object, memory: object | None) -> PipelineService:
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        strategist_agent=_MarkdownFallbackStrategist(),
        memory_service=memory,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()
    return service


@pytest.fixture(autouse=True)
def _stub_fact_extractors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [],
    )
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_scout_facts",
        lambda _payload: [],
    )


@pytest.mark.asyncio
async def test_deep_scan_sse_emits_done_without_storing_verification_context() -> None:
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=_healthy_result()))
    memory = MagicMock()
    memory.retrieve_context = AsyncMock(return_value=_empty_memory_context())
    memory.store_interaction = AsyncMock()
    memory.store_verification_context = AsyncMock()

    service = _build_service(orchestrator=orchestrator, memory=memory)

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="offline-only")]
    parsed = [_parse_sse_frame(frame) for frame in frames]

    assert parsed[-1][0] == "done"
    assert parsed[-1][1]["markdown_compat"] == "Local evidence only."
    memory.store_interaction.assert_awaited_once()
    memory.store_verification_context.assert_not_awaited()


@pytest.mark.asyncio
async def test_deep_scan_sse_succeeds_when_memory_has_no_verification_cache_api() -> None:
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=_healthy_result()))
    memory = SimpleNamespace(
        retrieve_context=AsyncMock(return_value=_empty_memory_context()),
        store_interaction=AsyncMock(),
    )

    service = _build_service(orchestrator=orchestrator, memory=memory)

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="no-verify-cache")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    event_names = [event for event, _payload in parsed]

    assert event_names[-1] == "done"
    assert "error" not in event_names
    assert parsed[-1][1]["parts"] == []
    memory.store_interaction.assert_awaited_once()


@pytest.mark.asyncio
async def test_deep_scan_sse_converts_pipeline_failures_into_error_frames() -> None:
    orchestrator = SimpleNamespace(run=AsyncMock(side_effect=RuntimeError("LLM timeout")))
    service = _build_service(orchestrator=orchestrator, memory=None)

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="orch-fail")]
    parsed = [_parse_sse_frame(frame) for frame in frames]

    assert parsed[-1][0] == "error"
    assert parsed[-1][1]["code"] == "PIPELINE_FAILURE"
    assert "Data unavailable" in parsed[-1][1]["detail"]
