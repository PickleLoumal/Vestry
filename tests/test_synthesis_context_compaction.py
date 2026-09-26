from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.responses import assistant_message_events
from vestry.attribution.contracts import (
    AttributionRunSnapshot,
    CanonicalQuantity,
    EvidenceDraft,
)
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
    tool_pool_request_payload,
)
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.runtime.contracts import ContextCompactionEvent
from vestry.runtime.durable_intent import IntentFrontierState, stable_payload_sha256
from vestry.runtime.loop.compaction import (
    SUMMARIZATION_PROMPT,
    SUMMARY_PREFIX,
    ContextCompactionLimitError,
    estimate_provider_input_budget,
)
from vestry.runtime.loop.context_assembly import MessageTranscriptStore
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import TurnExecutionContext, TurnRequest
from vestry.runtime.loop_state import CompactionPrefill, ResponsesLoopState
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderModelInfo,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.transcript_items import contextual_user_message


def _empty_snapshot():
    return compile_tool_execution_snapshot(ToolRegistry(()))


def _frontier_tool_pool_request() -> dict[str, object]:
    return tool_pool_request_payload(ToolPoolRequest())


def _attribution_snapshot() -> AttributionRunSnapshot:
    return AttributionRun.open(
        run_id="run-compact",
        session_id="session-compact",
    ).freeze()


class _FakeProviderClient:
    enabled = True

    def __init__(self) -> None:
        self.requests: list[dict[str, object]] = []

    async def close(self) -> None:
        return None

    async def create(self, **kwargs):
        self.requests.append(dict(kwargs))
        if kwargs.get("stream") is not True:
            raise AssertionError("Codex-style compaction must stream")

        async def _stream():
            for event in assistant_message_events(
                "The user has financial anxiety and wants a June budget."
            ):
                yield event
            yield ResponseCompleted(
                response_id="resp-summary",
                usage={"input_tokens": 10, "output_tokens": 10},
                usage_reported=True,
            )

        return _stream()


class _FakeMemory:
    async def fetch_user_instructions(self, *, user_id):
        del user_id
        return []


def _context(
    *,
    context_window: int = 120_000,
    auto_compact_token_limit: int = 80_000,
    query: str = "继续细化六月预算",
) -> TurnExecutionContext:
    request = TurnRequest(
        run_id="run-compact",
        query=query,
        provider=ProviderName.XAI,
        provider_model="grok-test",
        session_id="session-compact",
        metadata={"session_id": "session-compact", "actor": "dev-token"},
    )
    return TurnExecutionContext(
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
            model_info=ProviderModelInfo(
                context_window=context_window,
                auto_compact_token_limit_override=auto_compact_token_limit,
                effective_context_window_percent=100,
                source_url="https://provider.example/models/grok-test",
            ),
        ),
        emitter=RunEventEmitter(run_id=request.run_id),
    )


@pytest.mark.asyncio
async def test_agent_executor_compacts_rollout_history_before_provider_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.model_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.runtime.transcript_items import (
        ContextCheckpointCapsule,
        ContextCheckpointItem,
        response_item_from_message,
    )

    captured_loop_input: list[dict[str, str]] = []
    persisted_checkpoints: list[object] = []

    class _FakeModelToolLoop:
        def __init__(self, **kwargs):
            del kwargs

        async def run(self, **kwargs):
            captured_loop_input.extend(kwargs["input"])
            yield RuntimeTextDelta(text="ok")
            yield RuntimeCompleted(
                response_id="resp-compact",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
                final_response_identity={
                    "response_id": "resp-compact",
                    "item_id": "msg-compact-final",
                    "output_index": 0,
                    "provider_turn": 0,
                    "phase": "final_answer",
                },
            )

    class _FakeEventStore:
        def __init__(self, *, memory):
            del memory

        async def append_context_checkpoint(self, **kwargs):
            persisted_checkpoints.append(kwargs["checkpoint"])
            return []

    previous_capsule = ContextCheckpointCapsule(
        window_id="cw_previous",
        first_window_id="cw_first",
        provider="xai",
        model="grok-test",
        active_user_request_sha256=stable_payload_sha256("Earlier request"),
        tool_snapshot_id=_empty_snapshot().snapshot_id,
        input_tokens_before=20_000,
        compaction_request_tokens=10_000,
        input_tokens_after=1_000,
        reserved_output_tokens=4_096,
        rewritten_tool_outputs=0,
        omitted_tool_output_bytes=0,
        removed_history_groups=0,
    )
    previous_checkpoint = ContextCheckpointItem(
        message="Earlier summary",
        replacement_history=[
            response_item_from_message(role="user", content="Earlier summary")
        ],
        original_item_count=2,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-previous",
        capsule=previous_capsule,
    )

    class _TranscriptStore:
        def history_messages(self):
            return [
                {"role": "user", "content": "那我最近有点财务焦虑怎么办"},
                {"role": "assistant", "content": "先拆现金流和缓冲金。"},
                {
                    "role": "user",
                    "content": (
                        "很好 现在再结合我的真实历史开支 给我一份合理的六月预算"
                    ),
                },
            ]

        def history_pairs(self):
            return []

        def latest_context_checkpoint(self):
            return previous_checkpoint

        def attribution_snapshots_for_replay(self):
            return ()

    async def _fake_build_transcript_store(**kwargs):
        del kwargs
        return _TranscriptStore()

    monkeypatch.setattr(execution, "ModelToolLoop", _FakeModelToolLoop)
    monkeypatch.setattr(
        execution,
        "_build_transcript_store",
        _fake_build_transcript_store,
    )
    monkeypatch.setattr(execution, "ChatRunEventStore", _FakeEventStore)
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            skill_discovery_enabled=False,
            context_compaction_enabled=True,
        ),
    )

    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )

    context = _context(context_window=10_000, auto_compact_token_limit=20)
    await service(context)

    assert len(persisted_checkpoints) == 1
    persisted_capsule = persisted_checkpoints[0].capsule
    assert persisted_capsule is not None
    assert persisted_capsule.first_window_id == "cw_first"
    assert persisted_capsule.previous_window_id == "cw_previous"
    assert captured_loop_input[0]["role"] == "system"
    assert captured_loop_input[0]["content"].startswith("System prompt.")
    assert "Active intent completion contract" not in captured_loop_input[0]["content"]
    assert captured_loop_input[-2]["content"].startswith(SUMMARY_PREFIX)
    assert captured_loop_input[-1] == {"role": "user", "content": "继续细化六月预算"}
    compaction_events = [
        event
        for event in context.emitter.events
        if isinstance(event, ContextCompactionEvent)
    ]
    assert [event.status for event in compaction_events] == ["started", "completed"]
    assert compaction_events[0].item_id == compaction_events[1].item_id


@pytest.mark.asyncio
async def test_transcript_compaction_rejects_an_unshrinkable_fixed_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    persisted_checkpoints: list[object] = []

    class _FakeEventStore:
        def __init__(self, *, memory):
            del memory

        async def append_context_checkpoint(self, **kwargs):
            persisted_checkpoints.append(kwargs["checkpoint"])
            return []

    monkeypatch.setattr(execution, "ChatRunEventStore", _FakeEventStore)
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    transcript = MessageTranscriptStore(
        messages=({"role": "user", "content": "historical message " * 20},)
    )

    with pytest.raises(ContextCompactionLimitError, match="fixed provider context"):
        await service._compact_transcript_if_needed(
            context=_context(context_window=10_000, auto_compact_token_limit=20),
            transcript_store=transcript,
            session_id="session-compact",
            system_prompt="fixed-system-prefix " * 2_000,
            attribution_snapshot=_attribution_snapshot(),
            evidence_ids=(),
            tool_snapshot_id=_empty_snapshot().snapshot_id,
        )

    assert persisted_checkpoints == []


@pytest.mark.asyncio
async def test_intent_frontier_rejects_unshrinkable_canonical_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    fixed_system = "financial-system-contract " * 2_000
    state = IntentFrontierState(
        frontier_index=2,
        provider_model="grok-test",
        tool_snapshot_id="sha256:" + "1" * 64,
        tool_pool_request=_frontier_tool_pool_request(),
        previous_response_id="resp-2",
        continuation_state=None,
        next_input=[{"role": "user", "content": "Continue."}],
        loop_state=ResponsesLoopState.create(
            compaction_initial_input=(
                {"role": "system", "content": fixed_system},
                {"role": "user", "content": "Analyze the ledger."},
            ),
            compaction_prefill=CompactionPrefill(
                source="server_observed",
                input_tokens=0,
            ),
        ),
        active_context_tokens=500,
    )

    with pytest.raises(ContextCompactionLimitError, match="canonical provider context"):
        await service._compact_intent_frontier_if_needed(
            context=_context(context_window=10_000, auto_compact_token_limit=20),
            state=state,
            attribution_run=AttributionRun.open(
                run_id="run-compact", session_id="session-compact"
            ),
            system_prompt=fixed_system,
        )


@pytest.mark.asyncio
async def test_transcript_compaction_fails_if_checkpoint_cannot_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    activities: list[tuple[str, str, dict[str, object]]] = []

    class _FailingEventStore:
        def __init__(self, *, memory):
            del memory

        async def append_context_checkpoint(self, **_kwargs):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(execution, "ChatRunEventStore", _FailingEventStore)
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )

    with pytest.raises(ContextCompactionLimitError, match="checkpoint commit"):
        await service._compact_transcript_if_needed(
            context=_context(context_window=10_000, auto_compact_token_limit=20),
            transcript_store=MessageTranscriptStore(
                messages=({"role": "user", "content": "historical message " * 20},)
            ),
            session_id="session-compact",
            system_prompt="System prompt.",
            attribution_snapshot=_attribution_snapshot(),
            evidence_ids=(),
            tool_snapshot_id=_empty_snapshot().snapshot_id,
            publish_compaction_activity=lambda status, window_id, metadata: (
                activities.append((status, window_id, dict(metadata)))
            ),
        )

    assert [activity[0] for activity in activities] == ["started", "failed"]
    assert activities[0][1] == activities[1][1]


@pytest.mark.asyncio
async def test_intent_frontier_compaction_rewrites_oversized_tool_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    persisted: list[object] = []
    activities: list[tuple[str, str, dict[str, object]]] = []

    class _FakeEventStore:
        def __init__(self, *, memory):
            del memory

        async def append_context_checkpoint(self, **kwargs):
            persisted.append(kwargs["checkpoint"])
            return []

    monkeypatch.setattr(execution, "ChatRunEventStore", _FakeEventStore)
    monkeypatch.setattr(
        execution,
        "resolve_provider_model_info",
        lambda **_: ProviderModelInfo(
            context_window=120_000,
            auto_compact_token_limit_override=80_000,
            effective_context_window_percent=100,
            source_url="https://provider.example/models/grok-fallback",
        ),
    )
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
        ),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    state = IntentFrontierState(
        frontier_index=3,
        provider_model="grok-fallback",
        tool_snapshot_id="sha256:" + "1" * 64,
        tool_pool_request=_frontier_tool_pool_request(),
        previous_response_id="resp-3",
        continuation_state=None,
        next_input=[
            {
                "type": "function_call_output",
                "call_id": "call-large",
                "output": "x" * 600_000,
            }
        ],
        loop_state=ResponsesLoopState.create(
            compaction_initial_input=(
                {"role": "system", "content": "System prompt."},
                {"role": "user", "content": "继续细化六月预算"},
            ),
            compaction_prefill=CompactionPrefill(
                source="server_observed",
                input_tokens=0,
            ),
            response_items=(
                {
                    "type": "function_call",
                    "call_id": "call-large",
                    "wire_tool_name": "large_tool",
                    "effective_tool_name": "large_tool",
                    "tool_ref": "tool:large",
                    "arguments": "{}",
                },
                {
                    "type": "function_call_output",
                    "call_id": "call-large",
                    "output": "x" * 600_000,
                },
            ),
        ),
        active_context_tokens=None,
    )

    context = _context()
    result = await service._compact_intent_frontier_if_needed(
        context=context,
        state=state,
        attribution_run=AttributionRun.open(
            run_id="run-compact", session_id="session-compact"
        ),
        system_prompt="System prompt.",
        publish_compaction_activity=lambda status, window_id, metadata: (
            activities.append((status, window_id, dict(metadata)))
        ),
    )

    assert result is not None
    assert result.checkpoint is not None
    assert result.checkpoint.capsule is not None
    assert result.checkpoint.capsule.provider == "xai"
    assert result.checkpoint.capsule.model == "grok-fallback"
    assert result.checkpoint.capsule.active_user_request_sha256 == (
        stable_payload_sha256("继续细化六月预算")
    )
    assert result.checkpoint.capsule.rewritten_tool_outputs == 1
    assert result.checkpoint.capsule.omitted_tool_output_bytes > 500_000
    assert result.checkpoint.capsule.input_tokens_after < 120_000
    assert result.checkpoint.capsule.window_id
    assert result.checkpoint.capsule.first_window_id == (
        result.checkpoint.capsule.window_id
    )
    assert result.checkpoint.capsule.previous_window_id is None
    assert [activity[0] for activity in activities] == ["started"]
    assert activities[0][1] == result.checkpoint.capsule.window_id
    assert persisted == []
    request = context.provider.client.requests[0]  # type: ignore[attr-defined]
    assert request["model"] == "grok-fallback"
    compact_input = request["input"]
    assert isinstance(compact_input, list)
    assert compact_input[-1] == {"role": "user", "content": SUMMARIZATION_PROMPT}
    assert any(
        item.get("type") == "function_call" and item.get("name") == "large_tool"
        for item in compact_input
    )
    compacted_output = next(
        item for item in compact_input if item.get("type") == "function_call_output"
    )
    assert compacted_output["output"] != "x" * 600_000
    assert "context-window compaction" in compacted_output["output"]
    assert "sha256" not in compacted_output["output"]
    assert estimate_provider_input_budget(compact_input).estimated_tokens < 120_000
    assert state.next_input[0]["output"] == "x" * 600_000
    assert request["extra_body"] is None
    assert request["stream"] is True
    assert request["max_output_tokens"] == 4096


@pytest.mark.asyncio
async def test_intent_frontier_rebuild_installs_one_clean_replacement_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    persisted: list[object] = []

    class _FakeEventStore:
        def __init__(self, *, memory):
            del memory

        async def append_context_checkpoint(self, **kwargs):
            persisted.append(kwargs["checkpoint"])
            return []

    monkeypatch.setattr(execution, "ChatRunEventStore", _FakeEventStore)
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
        ),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    state = IntentFrontierState(
        frontier_index=3,
        provider_model="grok-test",
        tool_snapshot_id="sha256:" + "1" * 64,
        tool_pool_request=_frontier_tool_pool_request(),
        previous_response_id="resp-3",
        continuation_state=None,
        next_input=[
            {
                "type": "function_call_output",
                "call_id": "call-large",
                "output": "TOOL_PAYLOAD_SENTINEL" * 20_000,
            },
            contextual_user_message(
                source="runtime_evidence_update", content="LATEST_EVIDENCE_SENTINEL"
            ),
        ],
        loop_state=ResponsesLoopState.create(
            compaction_initial_input=(
                {"role": "system", "content": "System prompt."},
                {"role": "user", "content": "继续细化六月预算"},
            ),
            compaction_prefill=CompactionPrefill(
                source="server_observed",
                input_tokens=0,
            ),
            response_items=(
                {
                    "type": "function_call",
                    "call_id": "call-large",
                    "wire_tool_name": "large_tool",
                    "effective_tool_name": "large_tool",
                    "tool_ref": "tool:large",
                    "arguments": "{}",
                },
                {
                    "type": "function_call_output",
                    "call_id": "call-large",
                    "output": "TOOL_PAYLOAD_SENTINEL" * 20_000,
                },
            ),
        ),
        active_context_tokens=90_000,
    )
    attribution_run = AttributionRun.open(
        run_id="run-compact",
        session_id="session-compact",
    )
    attribution_run.ingest_tool_result(
        call_id="call-large",
        tool_name="large_tool",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Last 90 days merchant spend",
                display_value="HKD 138.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("138.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-05-08/2026-08-05",
                    entity_scope="merchant:HKD:corner tea",
                    measure="merchant_spend",
                    aggregation="sum",
                ),
                source_revision="ledger-revision-1",
                locator="merchants.0.total_amount",
            ),
        ),
    )
    state = replace(
        state,
        loop_state=state.loop_state.updated(
            visible_evidence_ids=(attribution_run.freeze().evidence[0].evidence_id,)
        ),
    )

    result = await service._compact_intent_frontier_if_needed(
        context=_context(),
        state=state,
        attribution_run=attribution_run,
        system_prompt="System prompt.",
    )

    assert result is not None
    serialized = str(result.next_input)
    assert "TOOL_PAYLOAD_SENTINEL" not in serialized
    assert "pending_provider_input" not in serialized
    assert "<active-intent-checkpoint>" not in serialized
    assert "LATEST_EVIDENCE_SENTINEL" not in serialized
    assert "Last 90 days merchant spend" in serialized
    assert serialized.count("Last 90 days merchant spend") == 1
    assert "](value:v1)" in serialized
    assert attribution_run.freeze().evidence[0].source_revision == "ledger-revision-1"
    assert len(serialized) < 10_000
    assert [item.get("role") for item in result.next_input] == [
        "system",
        "system",
        "user",
        "user",
    ]
    assert result.next_input[-1]["content"].startswith(
        "Another language model started to solve this problem"
    )
    assert result.checkpoint is not None
    assert result.checkpoint.capsule is not None
    assert result.checkpoint.capsule.evidence_ids == (
        attribution_run.freeze().evidence[0].evidence_id,
    )
    assert result.checkpoint.capsule.tool_call_ids == ("call-large",)
    assert result.checkpoint.capsule.tool_snapshot_id == state.tool_snapshot_id
    assert persisted == []


@pytest.mark.asyncio
async def test_intent_frontier_compaction_preserves_exact_active_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    active_request = "逐项核对这份长期财务计划: " + "现金流约束; " * 24_000
    context = _context(query=active_request)
    state = IntentFrontierState(
        frontier_index=2,
        provider_model="grok-test",
        tool_snapshot_id=_empty_snapshot().snapshot_id,
        tool_pool_request=_frontier_tool_pool_request(),
        previous_response_id="resp-2",
        continuation_state=None,
        next_input=[{"role": "user", "content": "再加入退休情景。"}],
        loop_state=ResponsesLoopState.create(
            compaction_count=1,
            compaction_initial_input=(),
            response_items=(
                {
                    "type": "message",
                    "role": "user",
                    "content": active_request,
                },
            ),
            compaction_prefill=CompactionPrefill(
                source="server_observed",
                input_tokens=0,
            ),
        ),
        active_context_tokens=90_000,
    )

    result = await service._compact_intent_frontier_if_needed(
        context=context,
        state=state,
        attribution_run=AttributionRun.open(
            run_id="run-compact", session_id="session-compact"
        ),
        system_prompt="System prompt.",
    )

    assert result is not None
    active_request_items = [
        item
        for item in result.next_input
        if item.get("role") == "user" and item.get("content") == active_request
    ]
    assert len(active_request_items) == 1
    assert not any(
        "tokens truncated" in str(item.get("content", "")) for item in result.next_input
    )


@pytest.mark.asyncio
async def test_recompaction_uses_current_window_prefill_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
        ),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    state = IntentFrontierState(
        frontier_index=4,
        provider_model="grok-test",
        tool_snapshot_id="sha256:" + "1" * 64,
        tool_pool_request=_frontier_tool_pool_request(),
        previous_response_id="resp-4",
        continuation_state=None,
        next_input=[{"role": "user", "content": "Small evidence delta."}],
        loop_state=ResponsesLoopState.create(
            compaction_count=1,
            compaction_initial_input=(),
            compaction_prefill=CompactionPrefill(
                source="server_observed",
                input_tokens=90_000,
            ),
            response_items=(
                {
                    "type": "message",
                    "role": "user",
                    "content": "Rank merchants.",
                },
            ),
        ),
        active_context_tokens=90_000,
    )
    context = _context()

    result = await service._compact_intent_frontier_if_needed(
        context=context,
        state=state,
        attribution_run=AttributionRun.open(
            run_id="run-compact", session_id="session-compact"
        ),
        system_prompt="System prompt.",
    )

    assert result is None
    assert context.provider.client.requests == []  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_intent_frontier_compaction_reinjects_canonical_discovered_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.tool_contract import (
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.runtime.loop import execution

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
        ),
    )

    async def _handler(_arguments):
        return {"summary": "rates"}

    tool_def = ToolDef(
        name="market_fx_rates",
        input_schema={
            "type": "object",
            "properties": {
                "base_currency": {"type": "string"},
            },
            "required": ["base_currency"],
            "additionalProperties": False,
        },
        handler=_handler,
        description_builder="Read canonical foreign-exchange rates.",
        catalog=ToolCatalogSpec(namespace="market", exposure="searchable"),
        display=ToolDisplaySpec(capability_kind="read"),
    )
    response_registry = compile_tool_execution_snapshot(
        ToolRegistry((tool_def,)),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=response_registry,
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    catalog_revision = ToolRegistry(
        tool_defs=response_registry.tool_defs
    ).discovery_catalog_revision
    runtime_state = ToolRuntimeState(
        discovered_capabilities={
            "market_fx_rates@1": DiscoveredCapability(
                tool_ref="market_fx_rates@1",
                schema_digest=tool_def.schema_digest,
                catalog_revision=catalog_revision,
                discovered_at_turn=2,
                source="bm25",
            )
        }
    )

    result = await service._compact_intent_frontier_if_needed(
        context=_context(auto_compact_token_limit=10),
        state=IntentFrontierState(
            frontier_index=3,
            provider_model="grok-test",
            tool_snapshot_id="sha256:" + "1" * 64,
            tool_pool_request=_frontier_tool_pool_request(),
            previous_response_id="resp-3",
            continuation_state=None,
            next_input=[{"role": "user", "content": "Evidence delta."}],
            loop_state=ResponsesLoopState.create(
                compaction_initial_input=(
                    {"role": "system", "content": "System prompt."},
                    {"role": "user", "content": "Rank merchants."},
                ),
                compaction_prefill=CompactionPrefill(
                    source="server_observed",
                    input_tokens=0,
                ),
            ),
            active_context_tokens=90_000,
        ),
        attribution_run=AttributionRun.open(
            run_id="run-compact", session_id="session-compact"
        ),
        system_prompt="System prompt.",
        tool_runtime_state=runtime_state,
    )

    assert result is not None
    rendered = str(result.next_input)
    assert rendered.count("Evidence delta.") == 1
    assert "market_fx_rates@1" in rendered
    assert "base_currency" in rendered
    assert tool_def.schema_digest in rendered
    assert "do NOT run tool_search" not in rendered
    assert "runtime-authoritative" not in rendered


@pytest.mark.asyncio
async def test_intent_frontier_compaction_drops_previous_catalog_discovery_grant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.tool_contract import (
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.runtime.loop import execution

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )

    async def _handler(_arguments):
        return {"summary": "expenses"}

    old_tool = ToolDef(
        name="quant_get_expenses",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read expense comparison.",
        catalog=ToolCatalogSpec(exposure="searchable", contract_version="1"),
        display=ToolDisplaySpec(capability_kind="analysis"),
    )
    current_tool = ToolDef(
        name="quant_get_expenses",
        input_schema={
            "type": "object",
            "properties": {"trailing_months": {"type": "integer"}},
            "additionalProperties": False,
        },
        handler=_handler,
        description_builder="Read native calendar-month expense comparison.",
        catalog=ToolCatalogSpec(exposure="searchable", contract_version="2"),
        display=ToolDisplaySpec(capability_kind="analysis"),
    )
    old_registry = ToolRegistry((old_tool,))
    current_snapshot = compile_tool_execution_snapshot(ToolRegistry((current_tool,)))
    runtime_state = ToolRuntimeState(
        discovered_capabilities={
            old_tool.tool_ref: DiscoveredCapability(
                tool_ref=old_tool.tool_ref,
                schema_digest=old_tool.schema_digest,
                catalog_revision=old_registry.discovery_catalog_revision,
                discovered_at_turn=1,
                source="exact",
            )
        }
    )
    service = execution.AgentTurnExecutor(
        tool_registry=current_snapshot,
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )

    result = await service._compact_intent_frontier_if_needed(
        context=_context(auto_compact_token_limit=10),
        state=IntentFrontierState(
            frontier_index=3,
            provider_model="grok-test",
            tool_snapshot_id=current_snapshot.snapshot_id,
            tool_pool_request=_frontier_tool_pool_request(),
            previous_response_id="resp-3",
            continuation_state=None,
            next_input=[{"role": "user", "content": "Expense evidence delta."}],
            loop_state=ResponsesLoopState.create(
                compaction_initial_input=(
                    {"role": "system", "content": "System prompt."},
                    {"role": "user", "content": "Compare expenses."},
                ),
                compaction_prefill=CompactionPrefill(
                    source="server_observed",
                    input_tokens=0,
                ),
            ),
            active_context_tokens=90_000,
        ),
        attribution_run=AttributionRun.open(
            run_id="run-compact", session_id="session-compact"
        ),
        system_prompt="System prompt.",
        tool_runtime_state=runtime_state,
    )

    assert result is not None
    assert old_tool.tool_ref not in str(result.next_input)
    assert runtime_state.discovered_capabilities == {}


@pytest.mark.asyncio
async def test_compaction_drops_orphan_output_like_codex_prompt_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
        ),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        system_prompt_builder=lambda **_: "System prompt.",
        memory_service=_FakeMemory(),  # type: ignore[arg-type]
    )
    state = IntentFrontierState(
        frontier_index=3,
        provider_model="grok-test",
        tool_snapshot_id="sha256:" + "1" * 64,
        tool_pool_request=_frontier_tool_pool_request(),
        previous_response_id="resp-3",
        continuation_state=None,
        next_input=[
            {
                "type": "function_call_output",
                "call_id": "call-unpaired",
                "output": "must stay on the current chain",
            }
        ],
        loop_state=ResponsesLoopState.create(
            compaction_initial_input=(
                {"role": "system", "content": "System prompt."},
                {"role": "user", "content": "继续细化六月预算"},
            ),
            compaction_prefill=CompactionPrefill(
                source="server_observed",
                input_tokens=0,
            ),
        ),
        active_context_tokens=90_000,
    )
    context = _context()

    result = await service._compact_intent_frontier_if_needed(
        context=context,
        state=state,
        attribution_run=AttributionRun.open(
            run_id="run-compact",
            session_id="session-compact",
        ),
        system_prompt="System prompt.",
    )

    assert result is not None
    compact_input = context.provider.client.requests[0]["input"]  # type: ignore[attr-defined]
    assert isinstance(compact_input, list)
    assert all(item.get("call_id") != "call-unpaired" for item in compact_input)
