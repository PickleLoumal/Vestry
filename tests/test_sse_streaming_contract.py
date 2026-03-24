"""Contract tests for tool-calling SSE helpers."""

from __future__ import annotations

import inspect
import json
from types import SimpleNamespace
from typing import Annotated, get_args, get_origin, get_type_hints
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.application.services.pipeline import (
    PipelineService,
    SseProtocolOrderError,
    build_done_event,
    ensure_fact_emitted_before_reference,
    to_sse,
)
from vestry.domain.health import DataHealthReport
from vestry.domain.interfaces.agents import IPipelineService
from vestry.infrastructure.clients.llm import TextDelta, ToolCallDelta
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord
from vestry.presentation.routers.agents import analyze_sse
from vestry.presentation.schemas.streaming import FactRow, SseDonePayload, SseLogPayload


def test_to_sse_log_single_line_compact_json() -> None:
    payload = SseLogPayload(
        agent="quant",
        action="Test action",
        timestamp=1.0,
        elapsed_ms=10,
        phase="tools",
    )
    frame = to_sse("log", payload)
    assert frame.startswith("event: log\n")
    assert frame.endswith("\n\n")
    lines = [ln for ln in frame.split("\n") if ln]
    assert len(lines) == 2
    assert lines[0] == "event: log"
    assert lines[1].startswith("data: ")
    raw_json = lines[1][len("data: ") :]
    parsed = json.loads(raw_json)
    assert parsed["type"] == "log"
    assert parsed["agent"] == "quant"
    # compact: no space after ':' or ','
    assert ": " not in raw_json
    assert ", " not in raw_json


def _fact_row(**overrides: object) -> FactRow:
    payload: dict[str, object] = {
        "id": "fact_0001",
        "source": "quant",
        "kind": "metric",
        "label": "Runway",
        "numeric_value": 7.5,
        "display_value": "7.5 months",
        "unit": "months",
        "currency": None,
        "query_timestamp": "2026-03-23T00:00:00Z",
        "tool_name": "quant_runway",
        "api_endpoint": None,
        "field_path": None,
        "raw_fields": None,
        "url": None,
        "calculation_method": "cash / burn",
        "confidence": 1.0,
        "fact_scope": "user_financial",
        "group": "runway",
        "display_order": 0,
    }
    payload.update(overrides)
    return FactRow(**payload)


def test_build_done_event_fields() -> None:
    fact = _fact_row()
    ev = build_done_event(
        parts=[
            {"type": "text", "text": "Runway is "},
            {"type": "ref", "fact_id": fact.id},
        ],
        facts=[fact],
        formulas={"runway": r"\frac{cash}{burn}"},
        formula_fact_ids={"runway": [fact.id]},
        stream_version="sse_v2",
        markdown_compat=None,
    )
    assert isinstance(ev, SseDonePayload)
    dumped = ev.model_dump(mode="json")
    assert dumped["parts"] == [
        {"type": "text", "text": "Runway is "},
        {"type": "ref", "fact_id": "fact_0001"},
    ]
    assert dumped["facts"][0]["id"] == "fact_0001"
    assert dumped["formulas"] == {"runway": r"\frac{cash}{burn}"}
    assert dumped["formula_fact_ids"] == {"runway": ["fact_0001"]}
    assert dumped["stream_version"] == "sse_v2"
    assert dumped.get("markdown_compat") is None


def test_ref_before_fact_raises() -> None:
    with pytest.raises(SseProtocolOrderError, match="before fact"):
        ensure_fact_emitted_before_reference(set(), "missing_id")


def test_pipeline_protocol_declares_deep_scan_sse() -> None:
    assert "deep_scan_sse" in IPipelineService.__dict__
    signature = inspect.signature(IPipelineService.__dict__["deep_scan_sse"])
    assert list(signature.parameters) == ["self", "query", "session_id", "provider"]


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


class _ToolStrategist:
    async def synthesize_stream(self, **kwargs):
        if kwargs.get("markdown_compat"):
            yield "fallback markdown"
            return
        yield TextDelta(text="Runway is ")
        yield ToolCallDelta(
            id="call_1",
            name="cite_fact",
            arguments='{"fact_id":"fact_0001"}',
        )
        yield TextDelta(text=" after the purchase.")

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_deep_scan_sse_critical_health_uses_done_not_document_commit() -> None:
    result = OrchestrationResult(
        output_schema="general_advice",
        quant_report=None,
        scout_payload=None,
        health=DataHealthReport.unavailable(
            failed_sources=["ledger"],
            error="database offline",
        ),
        tool_calls=[],
        reasoning="unavailable",
        cfo_knowledge=[],
    )
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=result))
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        strategist_agent=MagicMock(),
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="sse-critical")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    event_names = [event for event, _payload in parsed]

    assert "document_commit" not in event_names
    assert event_names[-1] == "done"

    done_payload = [payload for event, payload in parsed if event == "done"][-1]
    assert done_payload["parts"] == []
    assert done_payload["facts"] == []
    assert done_payload["stream_version"] == "sse_v2"
    assert "Data unavailable" in done_payload["markdown_compat"]


@pytest.mark.asyncio
async def test_deep_scan_sse_wire_shape_uses_fact_delta_ref_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [
            {
                "source": "quant",
                "kind": "metric",
                "label": "Runway",
                "numeric_value": 7.5,
                "display_value": "7.5 months",
                "unit": "months",
                "fact_scope": "user_financial",
            }
        ],
    )
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_scout_facts",
        lambda _payload: [],
    )

    result = OrchestrationResult(
        output_schema="general_advice",
        quant_report=None,
        scout_payload={"source_urls": []},
        health=DataHealthReport.healthy(),
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=True)],
        reasoning="ok",
        cfo_knowledge=[],
    )
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=result))
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        strategist_agent=_ToolStrategist(),
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="sse-1")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    event_names = [event for event, _payload in parsed]

    assert set(event_names) <= {"log", "fact", "delta", "ref", "done", "error"}
    assert event_names.count("fact") == 1
    assert event_names.index("fact") < event_names.index("ref")
    assert event_names[-1] == "done"

    done_payload = [payload for event, payload in parsed if event == "done"][-1]
    assert done_payload["parts"] == [
        {"type": "text", "text": "Runway is "},
        {"type": "ref", "fact_id": "fact_0001"},
        {"type": "text", "text": " after the purchase."},
    ]
    assert done_payload["facts"][0]["id"] == "fact_0001"
    assert done_payload["stream_version"] == "sse_v2"
    assert done_payload.get("markdown_compat") is None


@pytest.mark.asyncio
async def test_deep_scan_sse_persists_same_parts_shape_and_version_as_wire_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [
            {
                "source": "quant",
                "kind": "metric",
                "label": "Runway",
                "numeric_value": 7.5,
                "display_value": "7.5 months",
                "unit": "months",
                "fact_scope": "user_financial",
            }
        ],
    )
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_scout_facts",
        lambda _payload: [],
    )

    result = OrchestrationResult(
        output_schema="general_advice",
        quant_report=None,
        scout_payload={"source_urls": []},
        health=DataHealthReport.healthy(),
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=True)],
        reasoning="ok",
        cfo_knowledge=[],
    )
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=result))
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
        strategist_agent=_ToolStrategist(),
        memory_service=memory,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="sse-2")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    done_payload = [payload for event, payload in parsed if event == "done"][-1]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.stream_version == done_payload["stream_version"] == "sse_v2"
    assert stored.document == done_payload["parts"]
    assert stored.markdown_compat == done_payload.get("markdown_compat")
