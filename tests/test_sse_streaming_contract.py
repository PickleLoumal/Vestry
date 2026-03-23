"""Contract tests for native SSE streaming helpers (Task 4)."""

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
    build_document_commit_event,
    ensure_fact_emitted_before_narrative_reference,
    to_sse,
)
from vestry.domain.interfaces.agents import IPipelineService
from vestry.domain.health import DataHealthReport
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord
from vestry.presentation.routers.agents import analyze_sse
from vestry.presentation.schemas.streaming import (
    FactRow,
    NarrativeDocument,
    SseDocumentCommitPayload,
    SseLogPayload,
)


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


def test_build_document_commit_event_fields() -> None:
    fact = FactRow(
        id="f1",
        source="quant",
        kind="metric",
        label="Net Worth",
        numeric_value=100.0,
        display_value="USD 100",
        unit=None,
        currency="USD",
        query_timestamp="2026-01-01T00:00:00Z",
        tool_name=None,
        api_endpoint=None,
        field_path=None,
        raw_fields=None,
        url=None,
        calculation_method=None,
        confidence=None,
        fact_scope="user_financial",
        group=None,
        display_order=None,
    )
    doc = NarrativeDocument(blocks=[])
    ev = build_document_commit_event(
        document=doc,
        facts=[fact],
        formulas={"k": "x"},
        formula_fact_ids={"k": ["f1"]},
        stream_version="sse_v1",
        markdown_compat="## hi",
    )
    assert isinstance(ev, SseDocumentCommitPayload)
    d = ev.model_dump(mode="json")
    assert d["document"] == {"blocks": []}
    assert len(d["facts"]) == 1
    assert d["facts"][0]["id"] == "f1"
    assert d["formulas"] == {"k": "x"}
    assert d["formula_fact_ids"] == {"k": ["f1"]}
    assert d["stream_version"] == "sse_v1"
    assert d["markdown_compat"] == "## hi"


def test_narrative_fact_before_fact_upsert_raises() -> None:
    with pytest.raises(SseProtocolOrderError, match="before fact_upsert"):
        ensure_fact_emitted_before_narrative_reference(set(), "missing_id")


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


class _StreamStrategist:
    async def synthesize_stream(self, **_kwargs):
        yield "hello"

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_deep_scan_sse_task4_wire_shape_uses_document_commit_skeleton(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [
            {
                "source": "quant",
                "kind": "metric",
                "label": "Net Worth",
                "numeric_value": 100.0,
                "display_value": "USD 100",
                "currency": "USD",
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
        strategist_agent=_StreamStrategist(),
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="sse-1")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    event_names = [event for event, _payload in parsed]

    assert set(event_names) <= {"log", "fact_upsert", "document_commit", "error"}
    assert not any(event.startswith("narrative_") for event in event_names)
    assert event_names[-1] == "document_commit"

    fact_upserts = [payload for event, payload in parsed if event == "fact_upsert"]
    assert len(fact_upserts) == 1

    document_commit = parsed[-1][1]
    assert document_commit["document"] == {"blocks": []}
    assert document_commit["facts"][0]["id"] == fact_upserts[0]["fact"]["id"]
    assert document_commit["stream_version"] == "sse_v1"
    assert document_commit["markdown_compat"] == "hello"
    assert document_commit["formulas"] == {}
    assert document_commit["formula_fact_ids"] == {}


@pytest.mark.asyncio
async def test_deep_scan_sse_persists_same_document_shape_and_version_as_wire_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [
            {
                "source": "quant",
                "kind": "metric",
                "label": "Net Worth",
                "numeric_value": 100.0,
                "display_value": "USD 100",
                "currency": "USD",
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
        strategist_agent=_StreamStrategist(),
        memory_service=memory,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="sse-2")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    document_commit = [payload for event, payload in parsed if event == "document_commit"][-1]

    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.stream_version == document_commit["stream_version"] == "sse_v1"
    assert stored.document == document_commit["document"] == {"blocks": []}
    assert stored.markdown_compat == document_commit["markdown_compat"] == "hello"
