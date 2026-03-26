"""Pipeline resilience regressions for the Responses-native stream."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.application.services.pipeline import PipelineService
from vestry.orchestrator.responses_loop import RuntimeCompleted


def _parse_sse_frame(frame: str) -> tuple[str, dict[str, object]]:
    lines = [line for line in frame.split("\n") if line]
    assert len(lines) == 2
    assert lines[0].startswith("event: ")
    assert lines[1].startswith("data: ")
    return lines[0].removeprefix("event: "), json.loads(lines[1][len("data: ") :])


class _EventOrchestrator:
    def __init__(self, events: list[object]) -> None:
        self._events = events

    async def close(self) -> None:
        return None

    async def run(self, *args, **kwargs):
        for event in self._events:
            yield event


class _FailingOrchestrator:
    async def close(self) -> None:
        return None

    async def run(self, *args, **kwargs):
        raise RuntimeError("LLM timeout")
        yield  # pragma: no cover


def _empty_memory_context() -> SimpleNamespace:
    return SimpleNamespace(
        is_empty=True,
        total_interactions=0,
        session_interactions=[],
        similar_interactions=[],
    )


def _build_service(*, orchestrator: object, memory: object | None) -> PipelineService:
    service = PipelineService(
        orchestrator=orchestrator,
        guardian_agent=MagicMock(),
        memory_service=memory,
    )
    service._sql_repo = SimpleNamespace(get_expense_category_names=AsyncMock(return_value=[]))
    service._store_success_case = AsyncMock()
    return service


@pytest.mark.asyncio
async def test_deep_scan_sse_emits_done_without_storing_verification_context() -> None:
    orchestrator = _EventOrchestrator(
        [
            RuntimeCompleted(
                response_id="resp_1",
                usage={"input_tokens": 2, "output_tokens": 1, "reasoning_tokens": 0},
            )
        ]
    )
    memory = MagicMock()
    memory.retrieve_context = AsyncMock(return_value=_empty_memory_context())
    memory.store_interaction = AsyncMock()
    memory.store_verification_context = AsyncMock()

    service = _build_service(orchestrator=orchestrator, memory=memory)

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="offline-only")]
    parsed = [_parse_sse_frame(frame) for frame in frames]

    assert parsed[-1][0] == "done"
    assert parsed[-1][1]["parts"] == [{"type": "text", "text": "Analysis complete."}]
    assert "markdown_compat" not in parsed[-1][1]
    memory.store_interaction.assert_awaited_once()
    memory.store_verification_context.assert_not_awaited()


@pytest.mark.asyncio
async def test_deep_scan_sse_succeeds_when_memory_has_no_verification_cache_api() -> None:
    orchestrator = _EventOrchestrator(
        [
            RuntimeCompleted(
                response_id="resp_2",
                usage={"input_tokens": 2, "output_tokens": 1, "reasoning_tokens": 0},
            )
        ]
    )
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
    assert parsed[-1][1]["parts"] == [{"type": "text", "text": "Analysis complete."}]
    memory.store_interaction.assert_awaited_once()


@pytest.mark.asyncio
async def test_deep_scan_sse_converts_pipeline_failures_into_error_frames() -> None:
    service = _build_service(orchestrator=_FailingOrchestrator(), memory=None)

    frames = [frame async for frame in service.deep_scan_sse(query="q", session_id="orch-fail")]
    parsed = [_parse_sse_frame(frame) for frame in frames]

    assert parsed[-1][0] == "error"
    assert parsed[-1][1]["code"] == "PIPELINE_FAILURE"
    assert "Data unavailable" in parsed[-1][1]["detail"]
