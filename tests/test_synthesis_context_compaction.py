from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.orchestrator.context_manager import ChatRunEventsTranscriptStore
from vestry.orchestrator.langgraph.types import (
    GraphNodeContext,
    GraphPhase,
    GraphRunRequest,
    GraphRunStatus,
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.transcript_items import response_item_from_message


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
        evidence=(),
        artifacts=(),
        answer_chunks=(),
        final_answer=None,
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
        return ChatRunEventsTranscriptStore(
            records=(
                SimpleNamespace(
                    run_id="r1",
                    item_kind="response_item",
                    event=response_item_from_message(
                        role="user",
                        content="那我最近有点财务焦虑怎么办",
                        run_id="r1",
                    ).model_dump(mode="json", exclude_none=True),
                ),
                SimpleNamespace(
                    run_id="r1",
                    item_kind="response_item",
                    event=response_item_from_message(
                        role="assistant",
                        content="先拆现金流和缓冲金。",
                        run_id="r1",
                    ).model_dump(mode="json", exclude_none=True),
                ),
                SimpleNamespace(
                    run_id="r2",
                    item_kind="response_item",
                    event=response_item_from_message(
                        role="user",
                        content=(
                            "很好 现在再结合我的真实历史开支 给我一份合理的六月预算"
                        ),
                        run_id="r2",
                    ).model_dump(mode="json", exclude_none=True),
                ),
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
