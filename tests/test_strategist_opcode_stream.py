"""Task 5 tests for strategist opcode parsing, translation, and SSE wiring."""

from __future__ import annotations

import inspect
import json
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.agents.strategist.agent import StrategistAgent
import vestry.agents.strategist.opcodes as strategist_opcodes
from vestry.application.services.pipeline import PipelineService
from vestry.domain.health import DataHealthReport
from vestry.domain.interfaces.agents import IStrategistAgent
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord

from vestry.agents.strategist.opcodes import (
    CloseOpcode,
    FactOpcode,
    OpcodeNarrativeTranslator,
    OpenOpcode,
    TextOpcode,
    normalize_to_document,
    parse_opcode_line,
    validate_opcode,
)


def test_parse_opcode_line_txt() -> None:
    assert parse_opcode_line('{"o":"txt","v":"Your runway is "}') == TextOpcode(
        v="Your runway is "
    )


def test_parse_opcode_line_fact() -> None:
    assert parse_opcode_line('{"o":"fact","id":"fact_0001"}') == FactOpcode(
        id="fact_0001"
    )


def test_parse_opcode_line_open_bullet_item() -> None:
    assert parse_opcode_line('{"o":"open","k":"b"}') == OpenOpcode(k="b")


def test_parse_opcode_line_repairs_trimmed_alias_payload() -> None:
    assert parse_opcode_line('  {"op":"txt","value":"Repaired."}  ') == TextOpcode(
        v="Repaired."
    )


@pytest.mark.parametrize("raw_opcode", [{"o": "br"}, {"o": "bullet"}])
def test_validate_opcode_rejects_reserved_v1_ops(raw_opcode: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="unsupported|v1"):
        validate_opcode(raw_opcode)


def test_normalize_to_document_builds_v1_blocks() -> None:
    document = normalize_to_document(
        [
            OpenOpcode(k="p"),
            TextOpcode(v="Your runway is "),
            FactOpcode(id="fact_0001"),
            TextOpcode(v=" after this expense."),
            CloseOpcode(),
        ]
    )

    assert document.model_dump(mode="python") == {
        "blocks": [
            {
                "id": "block_0001",
                "type": "paragraph",
                "parts": [
                    {"kind": "text", "text": "Your runway is "},
                    {"kind": "fact_ref", "fact_id": "fact_0001"},
                    {"kind": "text", "text": " after this expense."},
                ],
            }
        ]
    }


def test_translator_coalesces_txt_for_50ms_with_injected_clock() -> None:
    ticks = iter([1_000.0, 1_030.0, 1_040.0])
    translator = OpcodeNarrativeTranslator(
        fact_ids={"fact_0001"},
        clock_ms=lambda: next(ticks),
        text_coalesce_window_ms=50,
    )

    events = []
    events.extend(translator.push(OpenOpcode(k="p")))
    events.extend(translator.push(TextOpcode(v="Your runway is ")))
    events.extend(translator.push(TextOpcode(v="healthy.")))
    events.extend(translator.push(FactOpcode(id="fact_0001")))
    events.extend(translator.push(CloseOpcode()))
    events.extend(translator.flush())

    assert [event.name for event in events] == [
        "narrative_open",
        "narrative_text",
        "narrative_fact",
        "narrative_close",
    ]
    assert events[1].payload == {
        "block_id": "block_0001",
        "text": "Your runway is healthy.",
    }
    assert translator.document.model_dump(mode="python") == {
        "blocks": [
            {
                "id": "block_0001",
                "type": "paragraph",
                "parts": [
                    {"kind": "text", "text": "Your runway is healthy."},
                    {"kind": "fact_ref", "fact_id": "fact_0001"},
                ],
            }
        ]
    }


def test_translator_default_clock_uses_monotonic_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticks = iter([1.000, 1.040, 1.060])
    monkeypatch.setattr(
        strategist_opcodes.time,
        "monotonic",
        lambda: next(ticks),
    )
    translator = OpcodeNarrativeTranslator(text_coalesce_window_ms=50)

    events = []
    events.extend(translator.push(OpenOpcode(k="p")))
    events.extend(translator.push(TextOpcode(v="Alpha ")))
    events.extend(translator.push(TextOpcode(v="Beta")))
    events.extend(translator.push(TextOpcode(v=" Gamma")))
    events.extend(translator.push(CloseOpcode()))

    assert [event.name for event in events] == [
        "narrative_open",
        "narrative_text",
        "narrative_text",
        "narrative_close",
    ]
    assert events[1].payload["text"] == "Alpha Beta"
    assert events[2].payload["text"] == " Gamma"


def test_translator_emits_bullet_item_block_flow() -> None:
    translator = OpcodeNarrativeTranslator()

    events = []
    events.extend(translator.push(OpenOpcode(k="b")))
    events.extend(translator.push(TextOpcode(v="Diversify idle cash.")))
    events.extend(translator.push(CloseOpcode()))
    events.extend(translator.flush())

    assert [event.name for event in events] == [
        "narrative_open",
        "narrative_text",
        "narrative_close",
    ]
    assert events[0].payload == {
        "block_id": "block_0001",
        "block_type": "bullet_item",
    }
    assert translator.document.model_dump(mode="python") == {
        "blocks": [
            {
                "id": "block_0001",
                "type": "bullet_item",
                "parts": [
                    {"kind": "text", "text": "Diversify idle cash."},
                ],
            }
        ]
    }


def test_translator_auto_closes_open_block_at_eof() -> None:
    translator = OpcodeNarrativeTranslator()

    events = []
    events.extend(translator.push(OpenOpcode(k="p")))
    events.extend(translator.push(TextOpcode(v="EOF-safe body.")))
    events.extend(translator.flush())

    assert [event.name for event in events] == [
        "narrative_open",
        "narrative_text",
        "narrative_close",
    ]
    assert events[-1].payload == {"block_id": "block_0001"}
    assert translator.document.model_dump(mode="python") == {
        "blocks": [
            {
                "id": "block_0001",
                "type": "paragraph",
                "parts": [{"kind": "text", "text": "EOF-safe body."}],
            }
        ]
    }


@pytest.mark.asyncio
async def test_structured_fallback_sanitizes_markdown_before_txt_opcodes() -> None:
    agent = StrategistAgent()
    agent.llm = SimpleNamespace(enabled=False)

    lines = [
        line
        async for line in agent.synthesize_stream(
            scout=None,
            quant={
                "simulation": {
                    "status": "SAFE",
                    "expense_currency": "USD",
                    "expense_buffered_reporting_amount": 1000,
                    "reporting_currency": "USD",
                    "runway_post_months": 6.0,
                }
            },
            issues=[],
            markdown_compat=False,
        )
    ]
    opcodes = [parse_opcode_line(line) for line in lines]

    assert opcodes[0] == OpenOpcode(k="p")
    assert opcodes[-1] == CloseOpcode()
    assert isinstance(opcodes[1], TextOpcode)
    assert opcodes[1].v == "SAFE: Expense of USD 1,000 would leave 6.0 months runway."
    assert "**" not in opcodes[1].v


def _parse_sse_frame(frame: str) -> tuple[str, dict[str, object]]:
    lines = [line for line in frame.split("\n") if line]
    assert len(lines) == 2
    assert lines[0].startswith("event: ")
    assert lines[1].startswith("data: ")
    return lines[0].removeprefix("event: "), json.loads(lines[1][len("data: ") :])


class _ScriptedStrategist:
    def __init__(self, *, opcode_lines: list[str], markdown_fallback: str) -> None:
        self._opcode_lines = opcode_lines
        self._markdown_fallback = markdown_fallback
        self.structured_calls = 0
        self.markdown_calls = 0
        self.last_structured_facts = None
        self.last_markdown_compat = None

    async def synthesize_stream(
        self,
        scout,
        quant,
        issues,
        user_query="",
        memory_context=None,
        cfo_knowledge=None,
        facts=None,
        markdown_compat: bool = False,
    ):
        del scout, quant, issues, user_query, memory_context, cfo_knowledge
        self.last_structured_facts = facts
        self.last_markdown_compat = markdown_compat
        if markdown_compat:
            self.markdown_calls += 1
            yield self._markdown_fallback
            return

        self.structured_calls += 1
        for line in self._opcode_lines:
            yield line

    async def close(self) -> None:
        return None


class _ControlledStrategist:
    def __init__(self, *, markdown_fallback: str = "Legacy fallback.") -> None:
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._markdown_fallback = markdown_fallback
        self.structured_calls = 0
        self.markdown_calls = 0
        self.last_structured_facts = None
        self.last_markdown_compat = None

    def push(self, line: str) -> None:
        self._queue.put_nowait(line)

    def finish(self) -> None:
        self._queue.put_nowait(None)

    async def synthesize_stream(
        self,
        scout,
        quant,
        issues,
        user_query="",
        memory_context=None,
        cfo_knowledge=None,
        facts=None,
        markdown_compat: bool = False,
    ):
        del scout, quant, issues, user_query, memory_context, cfo_knowledge
        self.last_structured_facts = facts
        self.last_markdown_compat = markdown_compat
        if markdown_compat:
            self.markdown_calls += 1
            yield self._markdown_fallback
            return

        self.structured_calls += 1
        while True:
            item = await self._queue.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        return None


def test_strategist_protocol_declares_structured_stream_params() -> None:
    signature = inspect.signature(IStrategistAgent.__dict__["synthesize_stream"])
    assert list(signature.parameters) == [
        "self",
        "scout",
        "quant",
        "issues",
        "user_query",
        "memory_context",
        "cfo_knowledge",
        "facts",
        "markdown_compat",
    ]
    assert signature.parameters["facts"].default is None
    assert signature.parameters["markdown_compat"].default is False


@pytest.mark.asyncio
async def test_deep_scan_sse_emits_narrative_events_and_commits_normalized_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [
            {
                "source": "quant",
                "kind": "metric",
                "label": "Runway",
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

    strategist = _ScriptedStrategist(
        opcode_lines=[
            '{"o":"open","k":"p"}',
            '{"o":"txt","v":"Your runway is "}',
            '{"o":"fact","id":"fact_0001"}',
            '{"o":"txt","v":" after this purchase."}',
            '{"o":"close"}',
        ],
        markdown_fallback="Legacy fallback.",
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
        strategist_agent=strategist,
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="task5-ok")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    event_names = [event for event, _payload in parsed]

    assert event_names.count("fact_upsert") == 1
    assert event_names.index("fact_upsert") < event_names.index("narrative_open")
    assert "narrative_text" in event_names
    assert "narrative_fact" in event_names
    assert "narrative_close" in event_names

    document_commit = [payload for event, payload in parsed if event == "document_commit"][-1]
    assert document_commit["document"] == {
        "blocks": [
            {
                "id": "block_0001",
                "type": "paragraph",
                "parts": [
                    {"kind": "text", "text": "Your runway is "},
                    {"kind": "fact_ref", "fact_id": "fact_0001"},
                    {"kind": "text", "text": " after this purchase."},
                ],
            }
        ]
    }
    assert document_commit["facts"][0]["id"] == "fact_0001"
    assert document_commit["markdown_compat"] == "Your runway is USD 100 after this purchase."
    assert strategist.structured_calls == 1
    assert strategist.markdown_calls == 0
    assert strategist.last_markdown_compat is False
    assert strategist.last_structured_facts is not None
    assert strategist.last_structured_facts[0].id == "fact_0001"


@pytest.mark.asyncio
async def test_deep_scan_sse_yields_narrative_incrementally_before_stream_completes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [
            {
                "source": "quant",
                "kind": "metric",
                "label": "Runway",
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

    strategist = _ControlledStrategist()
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
        strategist_agent=strategist,
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    stream = service.deep_scan_sse(query="q", session_id="task5-incremental")
    seen: list[tuple[str, dict[str, object]]] = []

    while True:
        event, payload = _parse_sse_frame(await asyncio.wait_for(stream.__anext__(), 0.5))
        seen.append((event, payload))
        if event == "fact_upsert":
            break

    strategist.push('{"o":"open","k":"p"}')
    strategist.push('{"o":"txt","v":"Streaming incrementally."}')

    try:
        event, payload = _parse_sse_frame(await asyncio.wait_for(stream.__anext__(), 0.2))
    except TimeoutError:  # pragma: no cover - exercised in RED phase
        pytest.fail("expected narrative frame before strategist stream completed")

    seen.append((event, payload))
    assert event == "narrative_open"
    assert seen[-2][0] == "fact_upsert"
    assert payload == {
        "block_id": "block_0001",
        "block_type": "paragraph",
    }

    strategist.push('{"o":"fact","id":"fact_0001"}')
    strategist.push('{"o":"close"}')
    strategist.finish()

    tail = [_parse_sse_frame(frame) async for frame in stream]
    seen.extend(tail)
    event_names = [event_name for event_name, _payload in seen]
    assert "narrative_text" in event_names
    assert event_names.index("narrative_open") < event_names.index("document_commit")
    assert seen[-1][0] == "document_commit"


@pytest.mark.asyncio
async def test_deep_scan_sse_partial_health_injects_warning_block_into_document_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [
            {
                "source": "quant",
                "kind": "metric",
                "label": "Runway",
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

    strategist = _ScriptedStrategist(
        opcode_lines=[
            '{"o":"open","k":"p"}',
            '{"o":"txt","v":"Your runway is "}',
            '{"o":"fact","id":"fact_0001"}',
            '{"o":"close"}',
        ],
        markdown_fallback="Legacy fallback.",
    )

    health = DataHealthReport.partial(
        available=["ledger_sql"],
        failed=["market_data"],
    )
    result = OrchestrationResult(
        output_schema="general_advice",
        quant_report=None,
        scout_payload={"source_urls": []},
        health=health,
        tool_calls=[ToolCallRecord(name="quant_get_balance", ok=True)],
        reasoning="ok",
        cfo_knowledge=[],
    )
    orchestrator = SimpleNamespace(run=AsyncMock(return_value=result))
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        strategist_agent=strategist,
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="task5-warning")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    document_commit = [payload for event, payload in parsed if event == "document_commit"][-1]

    assert document_commit["document"]["blocks"][0] == {
        "id": "warning_0000",
        "type": "paragraph",
        "parts": [
            {
                "kind": "text",
                "text": "Some data sources are unavailable: market_data. Showing available data.",
            }
        ],
    }
    assert document_commit["document"]["blocks"][1]["id"] == "block_0001"
    assert document_commit["markdown_compat"].startswith(
        "> Some data sources are unavailable: market_data. Showing available data.\n\n"
    )


@pytest.mark.asyncio
async def test_deep_scan_sse_falls_back_when_fact_reference_arrives_before_fact_upsert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_quant_facts",
        lambda _payload: [],
    )
    monkeypatch.setattr(
        "vestry.application.services.pipeline.extract_scout_facts",
        lambda _payload: [],
    )

    strategist = _ScriptedStrategist(
        opcode_lines=[
            '{"o":"open","k":"p"}',
            '{"o":"txt","v":"Leaked prefix "}',
            '{"o":"fact","id":"fact_0001"}',
            '{"o":"close"}',
        ],
        markdown_fallback="Legacy fallback.",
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
        strategist_agent=strategist,
        memory_service=None,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="task5-fallback")]
    parsed = [_parse_sse_frame(frame) for frame in frames]
    event_names = [event for event, _payload in parsed]
    fallback_log_idx = next(
        index
        for index, (event, payload) in enumerate(parsed)
        if event == "log"
        and payload.get("action") == "Structured opcode stream invalid; using markdown fallback"
    )

    document_commit = [payload for event, payload in parsed if event == "document_commit"][-1]
    assert document_commit["document"] == {"blocks": []}
    assert document_commit["markdown_compat"] == "Legacy fallback."
    assert "narrative_open" in event_names
    assert not any(event == "narrative_fact" for event, _payload in parsed)
    assert event_names.index("narrative_open") < fallback_log_idx
    assert not any(
        event.startswith("narrative_") for event in event_names[fallback_log_idx + 1 :]
    )
    assert event_names[-1] == "document_commit"
    assert strategist.structured_calls == 1
    assert strategist.markdown_calls == 1
    assert strategist.last_markdown_compat is True
