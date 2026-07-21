from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.attribution import AttributionRun
from vestry.orchestrator.context_manager import MessageTranscriptStore
from vestry.orchestrator.langgraph.types import (
    GraphNodeContext,
    GraphPhase,
    GraphRunRequest,
    GraphRunStatus,
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.durable_intent import IntentFrontierState


class _FakeProviderClient:
    enabled = True

    async def close(self) -> None:
        return None

    async def create(self, **kwargs):
        if kwargs.get("stream") is False:
            return {
                "output_text": (
                    "The user has financial anxiety and wants a June budget."
                )
            }
        raise AssertionError("streaming create is handled by the fake loop")


class _FakeMemory:
    async def get_user_skill_preferences(self, _actor):
        return None

    async def fetch_user_instructions(self, *, user_id):
        del user_id
        return []


def _context() -> GraphNodeContext:
    request = GraphRunRequest(
        run_id="run-compact",
        query="继续细化六月预算",
        provider=ProviderName.XAI,
        provider_model="grok-test",
        thread_id="session-compact",
        metadata={"session_id": "session-compact", "actor": "dev-token"},
    )
    return GraphNodeContext(
        request=request,
        provider=ResolvedProvider(
            name=ProviderName.XAI,
            model="grok-test",
            client=_FakeProviderClient(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        ),
        phase=GraphPhase.SYNTHESIS,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.SYNTHESIS,
        phase_history=(GraphPhase.BOOTSTRAP, GraphPhase.PLANNING, GraphPhase.SYNTHESIS),
        events=(),
        context={},
        provenance=(),
        artifacts=(),
        draft_markdown=None,
        draft_visibility="user",
        attribution_snapshot=None,
        attributed_answer=None,
        usage=None,
        output=None,
        error=None,
    )


@pytest.mark.asyncio
async def test_synthesis_compacts_rollout_history_before_provider_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph import nodes
    from vestry.orchestrator.responses_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.orchestrator.tools import ResponseToolRegistry

    captured_loop_input: list[dict[str, str]] = []
    persisted_checkpoints: list[object] = []

    class _FakeResponsesAgentLoop:
        def __init__(self, **kwargs):
            del kwargs

        async def run(self, **kwargs):
            captured_loop_input.extend(kwargs["input"])
            yield RuntimeTextDelta(text="ok")
            yield RuntimeCompleted(
                response_id="resp-compact",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    class _FakeEventStore:
        def __init__(self, *, memory):
            del memory

        async def append_context_checkpoint(self, **kwargs):
            persisted_checkpoints.append(kwargs["checkpoint"])
            return []

    async def _fake_build_transcript_store(**kwargs):
        del kwargs
        return MessageTranscriptStore(
            messages=(
                {"role": "user", "content": "那我最近有点财务焦虑怎么办"},
                {"role": "assistant", "content": "先拆现金流和缓冲金。"},
                {
                    "role": "user",
                    "content": (
                        "很好 现在再结合我的真实历史开支 给我一份合理的六月预算"
                    ),
                },
            )
        )

    monkeypatch.setattr(nodes, "get_stream_writer", lambda: (lambda _event: None))
    monkeypatch.setattr(nodes, "ResponsesAgentLoop", _FakeResponsesAgentLoop)
    monkeypatch.setattr(nodes, "_build_transcript_store", _fake_build_transcript_store)
    monkeypatch.setattr(nodes, "ChatRunEventStore", _FakeEventStore)
    monkeypatch.setattr(
        nodes,
        "get_settings",
        lambda: SimpleNamespace(
            skill_discovery_enabled=False,
            context_compaction_enabled=True,
            context_compaction_max_prompt_tokens=30,
            context_compaction_compact_at_tokens=20,
            context_compaction_retained_user_message_tokens=80,
        ),
    )

    service = nodes.SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )

    await service(_context())

    assert len(persisted_checkpoints) == 1
    assert captured_loop_input[0] == {"role": "system", "content": "System prompt."}
    assert "Conversation summary:" in captured_loop_input[-2]["content"]
    assert captured_loop_input[-1] == {"role": "user", "content": "继续细化六月预算"}


@pytest.mark.asyncio
async def test_intent_frontier_uses_provider_prompt_usage_not_tool_payload_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph import nodes
    from vestry.orchestrator.tools import ResponseToolRegistry

    monkeypatch.setattr(
        nodes,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
            context_compaction_max_prompt_tokens=120_000,
            context_compaction_compact_at_tokens=80_000,
            context_compaction_retained_user_message_tokens=20_000,
        ),
    )
    service = nodes.SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    state = IntentFrontierState(
        frontier_index=3,
        provider_model="grok-test",
        previous_response_id="resp-3",
        continuation_state=None,
        next_input=[{"type": "function_call_output", "output": "pending"}],
        loop_state={},
        response_items=(
            {
                "type": "function_call_output",
                "call_id": "call-large",
                "output": "x" * 400_000,
            },
        ),
        provider_prompt_tokens=27_411,
    )

    result = await service._compact_intent_frontier_if_needed(
        context=_context(),
        state=state,
        attribution_run=AttributionRun.open(
            run_id="run-compact", session_id="session-compact"
        ),
        session_id="session-compact",
        user_id="dev-token",
        system_prompt="System prompt.",
    )

    assert result is None


@pytest.mark.asyncio
async def test_intent_frontier_rebuild_keeps_pending_input_once_and_omits_payloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph import nodes
    from vestry.orchestrator.tools import ResponseToolRegistry

    persisted: list[object] = []

    class _FakeEventStore:
        def __init__(self, *, memory):
            del memory

        async def append_context_checkpoint(self, **kwargs):
            persisted.append(kwargs["checkpoint"])
            return []

    monkeypatch.setattr(nodes, "ChatRunEventStore", _FakeEventStore)
    monkeypatch.setattr(
        nodes,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
            context_compaction_max_prompt_tokens=120_000,
            context_compaction_compact_at_tokens=80_000,
            context_compaction_retained_user_message_tokens=20_000,
        ),
    )
    service = nodes.SynthesisNodeService(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    state = IntentFrontierState(
        frontier_index=3,
        provider_model="grok-test",
        previous_response_id="resp-3",
        continuation_state=None,
        next_input=[
            {
                "type": "function_call_output",
                "call_id": "call-pending",
                "output": "PENDING_SENTINEL",
            }
        ],
        loop_state={"response_items": [{"output": "LOOP_SENTINEL"}]},
        response_items=(
            {
                "type": "function_call_output",
                "call_id": "call-large",
                "output": "TOOL_PAYLOAD_SENTINEL" * 10_000,
            },
        ),
        provider_prompt_tokens=90_000,
    )

    result = await service._compact_intent_frontier_if_needed(
        context=_context(),
        state=state,
        attribution_run=AttributionRun.open(
            run_id="run-compact", session_id="session-compact"
        ),
        session_id="session-compact",
        user_id="dev-token",
        system_prompt="System prompt.",
    )

    assert result is not None
    serialized = str(result.next_input)
    assert serialized.count("PENDING_SENTINEL") == 1
    assert "TOOL_PAYLOAD_SENTINEL" not in serialized
    assert "LOOP_SENTINEL" not in serialized
    assert len(persisted) == 1
