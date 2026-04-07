"""Live LangGraph SSE contract coverage plus isolated legacy helper regressions."""

from __future__ import annotations

import json
from typing import Annotated, get_args, get_origin, get_type_hints

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.pipeline import build_done_event, to_sse
from vestry.presentation.app import app
from vestry.presentation.routers.agents import (
    _runtime_event_to_sse,
    analyze_sse,
    router as agents_router,
)
from vestry.presentation.schemas.streaming import (
    FactRow,
    SourceRow,
    SseApprovalPayload,
    SseDonePayload,
    SseTextPayload,
)
from vestry.runtime import RunStartedEvent
from vestry.runtime.chat_service import LangGraphChatService


def test_legacy_pipeline_to_sse_text_single_line_compact_json() -> None:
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


def test_legacy_pipeline_build_done_event_fields() -> None:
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


def _parse_sse_frame(frame: str) -> tuple[str, dict[str, object]]:
    lines = [ln for ln in frame.split("\n") if ln]
    assert len(lines) == 2
    assert lines[0].startswith("event: ")
    assert lines[1].startswith("data: ")
    return lines[0].removeprefix("event: "), json.loads(lines[1][len("data: ") :])


def test_runtime_event_to_sse_emits_runtime_event_name_and_payload() -> None:
    frame = _runtime_event_to_sse(
        RunStartedEvent(
            run_id="run-123",
            sequence=0,
            graph="vestry_langgraph",
            input="How is my runway?",
            thread_id="session-123",
        )
    )

    event_name, payload = _parse_sse_frame(frame)
    assert event_name == "run_started"
    assert payload["event"] == "run_started"
    assert payload["run_id"] == "run-123"
    assert payload["thread_id"] == "session-123"


def test_analysis_service_is_history_only_surface() -> None:
    assert not hasattr(AnalysisService, "deep_scan_stream")


def test_agents_router_exposes_only_sse_chat_stream() -> None:
    route_paths = {route.path for route in agents_router.routes}
    assert "/analyze/sse" in route_paths
    assert "/analyze/stream" not in route_paths
    assert "/verify" not in route_paths


def test_analyze_sse_route_uses_langgraph_chat_service_dependency() -> None:
    annotation = get_type_hints(analyze_sse, include_extras=True)["chat_service"]
    assert get_origin(annotation) is Annotated
    assert get_args(annotation)[0] is LangGraphChatService


def test_openapi_advertises_runtime_text_event_stream_contract() -> None:
    schema = app.openapi()
    analyze_sse_operation = schema["paths"]["/agents/analyze/sse"]["post"]
    success_content = analyze_sse_operation["responses"]["200"]["content"]

    assert "text/event-stream" in success_content
    assert "application/json" not in success_content
    assert success_content["text/event-stream"]["schema"] == {
        "$ref": "#/components/schemas/RuntimeStreamEvent"
    }

    runtime_components = schema["components"]["schemas"]
    expected_names = {
        "RuntimeStreamEvent",
        "RunStartedEvent",
        "PhaseEvent",
        "RetrievalEvent",
        "ToolCallEvent",
        "ToolPermissionRequestEvent",
        "ToolPermissionResolvedEvent",
        "ToolResultEvent",
        "VerificationEvent",
        "ReasoningDeltaEvent",
        "ReasoningEvent",
        "AnswerDeltaEvent",
        "ArtifactEvent",
        "RunCompletedEvent",
        "RunFailedEvent",
    }
    assert expected_names.issubset(runtime_components)
    assert (
        runtime_components["RuntimeStreamEvent"]["discriminator"]["propertyName"]
        == "event"
    )
    assert len(runtime_components["RuntimeStreamEvent"]["oneOf"]) == 14


def test_openapi_no_longer_advertises_dead_stream_models() -> None:
    schema_names = set(app.openapi()["components"]["schemas"])
    assert "VerifyRequest" not in schema_names
    assert "VerifyResponse" not in schema_names
    assert "SseThinkingPayload" not in schema_names
    assert "SseToolStartPayload" not in schema_names
    assert "SseToolEndPayload" not in schema_names
    assert "SseTextPayload" not in schema_names
    assert "SseRefPayload" not in schema_names
    assert "SseApprovalPayload" not in schema_names
    assert "SseDonePayload" not in schema_names
    assert "SseErrorPayload" not in schema_names
    assert "SseSourcePayload" not in schema_names
    assert "SseFactPayload" not in schema_names
    assert "SseLogPayload" not in schema_names
    assert "LogChunk" not in schema_names
    assert "ProgressChunk" not in schema_names
    assert "ResultChunk" not in schema_names
    assert "TextStreamChunk" not in schema_names
    assert "StreamChunk" not in schema_names
