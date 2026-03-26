"""Contract tests for the Responses-native SSE helpers."""

from __future__ import annotations

import inspect
import json
from types import SimpleNamespace
from typing import Annotated, get_args, get_origin, get_type_hints
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.pipeline import PipelineService, build_done_event, to_sse
from vestry.domain.interfaces.agents import IPipelineService
from vestry.orchestrator.responses_loop import (
    RuntimeCompleted,
    RuntimeReasoning,
    RuntimeSource,
    RuntimeTextDelta,
    RuntimeToolEnd,
    RuntimeToolStart,
)
from vestry.presentation.routers.agents import analyze_sse, router as agents_router
from vestry.presentation.app import app
from vestry.presentation.schemas.streaming import (
    FactRow,
    SourceRow,
    SseApprovalPayload,
    SseDonePayload,
    SseTextPayload,
)


def test_to_sse_text_single_line_compact_json() -> None:
    payload = SseTextPayload(text="Runway is ")
    frame = to_sse("text", payload)
    assert frame.startswith("event: text\n")
    assert frame.endswith("\n\n")
    lines = [ln for ln in frame.split("\n") if ln]
    assert len(lines) == 2
    assert lines[0] == "event: text"
    raw_json = lines[1][len("data: ") :]
    parsed = json.loads(raw_json)
    assert parsed == {"text": "Runway is "}
    assert ": " not in raw_json
    assert ", " not in raw_json


def _fact_row(**overrides: object) -> FactRow:
    payload: dict[str, object] = {
        "id": "q_001",
        "source": "quant",
        "kind": "metric",
        "label": "Runway",
        "numeric_value": 7.5,
        "display_value": "7.5 months",
        "unit": "months",
        "currency": None,
        "query_timestamp": "2026-03-23T00:00:00Z",
        "tool_name": "quant_deep_scan",
        "api_endpoint": None,
        "field_path": None,
        "raw_fields": None,
        "url": None,
        "calculation_method": "cash / burn",
        "confidence": 1.0,
        "fact_scope": "user_financial",
        "group": "runway",
        "display_order": 1,
    }
    payload.update(overrides)
    return FactRow(**payload)


def _approval_payload() -> SseApprovalPayload:
    return SseApprovalPayload(
        proposal_id="prop_123",
        action_type="create_transaction",
        summary="Record Tokyo hotel expense",
        details={"currency": "HKD"},
        impact={"cash_delta": -88.2},
    )


def test_build_done_event_fields() -> None:
    fact = _fact_row()
    source = SourceRow(url="https://example.com", title="Example", source_type="web")
    approval = _approval_payload()
    ev = build_done_event(
        response_id="resp_123",
        parts=[
            {"type": "text", "text": "Runway is "},
            {"type": "ref", "fact_id": fact.id},
        ],
        facts=[fact],
        sources=[source],
        approvals=[approval],
        usage={"input_tokens": 8, "output_tokens": 12, "reasoning_tokens": 5},
        duration_ms=4321,
    )
    assert isinstance(ev, SseDonePayload)
    dumped = ev.model_dump(mode="json")
    assert dumped["response_id"] == "resp_123"
    assert dumped["parts"] == [
        {"type": "text", "text": "Runway is "},
        {"type": "ref", "fact_id": "q_001"},
    ]
    assert dumped["facts"][0]["id"] == "q_001"
    assert dumped["sources"] == [
        {"url": "https://example.com", "title": "Example", "source_type": "web"}
    ]
    assert dumped["approvals"] == [
        {
            "proposal_id": "prop_123",
            "action_type": "create_transaction",
            "summary": "Record Tokyo hotel expense",
            "details": {"currency": "HKD"},
            "impact": {"cash_delta": -88.2},
        }
    ]
    assert dumped["usage"] == {
        "input_tokens": 8,
        "output_tokens": 12,
        "reasoning_tokens": 5,
    }
    assert dumped["duration_ms"] == 4321
    assert "stream_version" not in dumped
    assert "markdown_compat" not in dumped


def test_pipeline_protocol_declares_deep_scan_sse() -> None:
    assert "deep_scan_sse" in IPipelineService.__dict__
    assert "deep_scan_stream" not in IPipelineService.__dict__
    signature = inspect.signature(IPipelineService.__dict__["deep_scan_sse"])
    assert list(signature.parameters) == ["self", "query", "session_id", "provider", "model"]


def test_analysis_service_is_history_only_surface() -> None:
    assert not hasattr(AnalysisService, "deep_scan_stream")


def test_agents_router_exposes_only_sse_chat_stream() -> None:
    route_paths = {route.path for route in agents_router.routes}
    assert "/analyze/sse" in route_paths
    assert "/analyze/stream" not in route_paths


def test_analyze_sse_route_uses_pipeline_protocol_dependency() -> None:
    annotation = get_type_hints(analyze_sse, include_extras=True)["pipeline"]
    assert get_origin(annotation) is Annotated
    assert get_args(annotation)[0] is IPipelineService


def _parse_sse_frame(frame: str) -> tuple[str, dict[str, object]]:
    lines = [ln for ln in frame.split("\n") if ln]
    assert len(lines) == 2
    assert lines[0].startswith("event: ")
    assert lines[1].startswith("data: ")
    return lines[0].removeprefix("event: "), json.loads(lines[1][len("data: ") :])


class _FakeOrchestrator:
    def __init__(self, events: list[object]) -> None:
        self._events = events

    async def close(self) -> None:
        return None

    async def run(self, *args, **kwargs):
        for event in self._events:
            yield event


@pytest.mark.asyncio
async def test_deep_scan_sse_wire_shape_includes_reasoning_token_updates() -> None:
    fact = _fact_row()
    approval = _approval_payload()
    orchestrator = _FakeOrchestrator(
        [
            RuntimeReasoning(reasoning_tokens=12),
            RuntimeToolStart(call_id="call_1", tool_name="quant_deep_scan", is_native=False),
            RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_deep_scan",
                is_native=False,
                summary="Computed deep financial health scan",
                output={
                    "summary": "Computed deep financial health scan",
                    "proposal": approval.model_dump(mode="json"),
                },
                duration_ms=47,
                facts=[fact.model_dump(mode="json")],
            ),
            RuntimeTextDelta(text="Runway is [ref:q_001]."),
            RuntimeSource(url="https://example.com", title="Example", source_type="web"),
            RuntimeCompleted(
                response_id="resp_123",
                usage={"input_tokens": 8, "output_tokens": 12, "reasoning_tokens": 5},
            ),
        ]
    )
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="sse-1")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    event_names = [event for event, _payload in parsed]

    assert event_names == [
        "thinking",
        "tool_start",
        "tool_end",
        "approval",
        "text",
        "ref",
        "text",
        "source",
        "done",
    ]

    thinking_payload = [payload for event, payload in parsed if event == "thinking"][0]
    assert thinking_payload == {"reasoning_tokens": 12}

    tool_end_payload = [payload for event, payload in parsed if event == "tool_end"][0]
    assert tool_end_payload["tool_name"] == "quant_deep_scan"
    assert tool_end_payload["evidence"][0]["id"] == "q_001"

    approval_payload = [payload for event, payload in parsed if event == "approval"][0]
    assert approval_payload == approval.model_dump(mode="json")

    done_payload = [payload for event, payload in parsed if event == "done"][-1]
    assert done_payload["response_id"] == "resp_123"
    assert done_payload["parts"] == [
        {"type": "text", "text": "Runway is "},
        {"type": "ref", "fact_id": "q_001"},
        {"type": "text", "text": "."},
    ]
    assert done_payload["facts"][0]["id"] == "q_001"
    assert done_payload["sources"] == [
        {"url": "https://example.com", "title": "Example", "source_type": "web"}
    ]
    assert done_payload["approvals"] == [approval.model_dump(mode="json")]
    assert done_payload["usage"] == {
        "input_tokens": 8,
        "output_tokens": 12,
        "reasoning_tokens": 5,
    }
    assert "stream_version" not in done_payload
    assert "markdown_compat" not in done_payload


def test_openapi_no_longer_advertises_dead_stream_models() -> None:
    schema_names = set(app.openapi()["components"]["schemas"])
    assert "SseFactPayload" not in schema_names
    assert "SseLogPayload" not in schema_names
    assert "LogChunk" not in schema_names
    assert "ProgressChunk" not in schema_names
    assert "ResultChunk" not in schema_names
    assert "TextStreamChunk" not in schema_names
    assert "StreamChunk" not in schema_names


@pytest.mark.asyncio
async def test_deep_scan_sse_persists_same_parts_shape_as_wire_done() -> None:
    fact = _fact_row()
    approval = _approval_payload()
    orchestrator = _FakeOrchestrator(
        [
            RuntimeToolStart(call_id="call_1", tool_name="quant_deep_scan", is_native=False),
            RuntimeToolEnd(
                call_id="call_1",
                tool_name="quant_deep_scan",
                is_native=False,
                summary="Computed deep financial health scan",
                output={
                    "summary": "Computed deep financial health scan",
                    "proposal": approval.model_dump(mode="json"),
                },
                duration_ms=47,
                facts=[fact.model_dump(mode="json")],
            ),
            RuntimeTextDelta(text="Runway is [ref:q_001]."),
            RuntimeCompleted(
                response_id="resp_123",
                usage={"input_tokens": 8, "output_tokens": 12, "reasoning_tokens": 5},
            ),
        ]
    )
    memory = MagicMock()
    memory.retrieve_context = AsyncMock(
        return_value=SimpleNamespace(
            is_empty=True,
            total_interactions=0,
            session_interactions=[],
            similar_interactions=[],
        )
    )
    memory.store_interaction = AsyncMock()
    memory.store_verification_context = AsyncMock()

    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=memory,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="sse-2")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    done_payload = [payload for event, payload in parsed if event == "done"][-1]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.document == done_payload["parts"]
    assert stored.facts == done_payload["facts"]
    assert stored.approvals == done_payload["approvals"]
    assert stored.stream_version == "sse_v3"
    assert stored.markdown_compat == "Runway is 7.5 months."
