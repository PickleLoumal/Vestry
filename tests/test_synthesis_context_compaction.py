from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.responses import assistant_message_events
from vestry.attribution.anchors import value_anchor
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
from vestry.runtime.contracts import WorkActivityEvent
from vestry.runtime.durable_intent import IntentFrontierState, stable_payload_sha256
from vestry.runtime.loop.compaction import (
    SUMMARIZATION_PROMPT,
    SUMMARY_PREFIX,
    ContextCompactionLimitError,
    estimate_provider_input_budget,
)
from vestry.runtime.loop.context import TurnContextSnapshot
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


@pytest.mark.asyncio
async def test_compaction_summary_uses_last_completed_message_only():
    from tests.test_model_tool_loop import _FakeResponsesClient
    from vestry.runtime.loop.execution import AgentTurnExecutor

    context = _context()
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(
                    "Interim explanation.", item_id="comment", phase="commentary"
                ),
                *assistant_message_events(
                    "Canonical handoff.",
                    item_id="summary",
                    phase="final_answer",
                    output_index=1,
                ),
                ResponseCompleted(response_id="summary-response", usage={}),
            ]
        ]
    )
    context = replace(
        context,
        provider=replace(context.provider, client=client, model="contract-test"),
    )
    result = await AgentTurnExecutor(
        tool_registry=_empty_snapshot(), system_prompt_builder=lambda **_: "System."
    )._summarize_for_compaction(
        context=context,
        messages=[{"role": "user", "content": "Original work."}],
        usage_scenario="context_compaction",
    )
    assert result == "Canonical handoff."


@pytest.mark.asyncio
@pytest.mark.parametrize("automation", [False, True])
@pytest.mark.parametrize("resume_after_compaction", [False, True])
@pytest.mark.parametrize(
    "steer_text", ["Keep the complete calendar months.", "Active question."]
)
async def test_compacted_tool_turn_survives_terminal_commit_and_next_turn(
    monkeypatch, resume_after_compaction, steer_text, automation
):
    from tests.test_context_assembly import _rec
    from tests.test_model_tool_loop import _FakeResponsesClient, _tool_snapshot
    from tests.test_session_actor_rollout_items import _run_output
    from vestry.infrastructure.clients.responses_types import ResponseToolCall
    from vestry.runtime.contracts import RunCompletedEvent
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted
    from vestry.runtime.loop.models import PendingTurnInput
    from vestry.runtime.session_actor import SessionActor

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    tool_calls = []

    async def read(_arguments, *, call_id):
        tool_calls.append(call_id)
        return {"balance": 100}

    registry = _tool_snapshot({"read_balance": read})
    if automation:
        registry = registry.recompile(
            replace(
                registry.request,
                mode="automation",
                automation_id="compaction-upgrade",
                enabled_tool_names=frozenset({"read_balance"}),
            )
        )
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="read-once", tool_name="read_balance", arguments="{}"
                ),
                ResponseCompleted(response_id="read", usage={}),
            ],
            [
                *assistant_message_events("Work summary.", item_id="summary"),
                ResponseCompleted(response_id="compact", usage={}),
            ],
            [
                *assistant_message_events("Canonical answer.", item_id="final"),
                ResponseCompleted(response_id="final", usage={}),
            ],
        ]
    )
    context = _context(auto_compact_token_limit=1, query="Active question.")
    context = replace(
        context,
        provider=replace(context.provider, client=client, model="contract-test"),
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=registry,
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System.",
    )
    attribution = AttributionRun.open(
        run_id=context.request.run_id, session_id=context.request.session_id
    )
    checkpoints = []

    async def compact(state):
        result = await executor._compact_intent_frontier_if_needed(
            context=context,
            state=replace(state, active_context_tokens=100_000),
            attribution_run=attribution,
            system_prompt="System.",
        )
        assert result is not None
        checkpoints.append(result.checkpoint)
        return result

    states = []
    memory_content = [
        {"type": "input_text", "text": "The saved reporting currency is HKD."}
    ]
    accepted = tuple(
        PendingTurnInput(
            client_user_message_id=f"steer-{index}",
            input=({"type": "text", "text": steer_text},),
        )
        for index in (1, 2)
    )

    async def pending_input_source():
        nonlocal accepted
        result, accepted = accepted, ()
        return result

    class StopAfterCommit(Exception):
        pass

    async def persist(state):
        assert state.resume_contract_id == registry.resume_contract_id
        assert state.resume_contract_id is not None
        states.append(state)
        if resume_after_compaction:
            raise StopAfterCommit

    events = []
    try:
        events = [
            e
            async for e in ModelToolLoop(client=client, tool_registry=registry).run(
                model="contract-test",
                input=[
                    {"role": "system", "content": "System."},
                    {"role": "developer", "content": memory_content},
                    {"role": "user", "content": "Earlier constraint."},
                    {"role": "assistant", "content": "Earlier answer."},
                    {"role": "user", "content": "Active question."},
                ],
                metadata={"run_id": context.request.run_id},
                frontier_compactor=compact,
                frontier_checkpoint_sink=persist,
                pending_input_source=pending_input_source,
            )
        ]
    except StopAfterCommit:
        state = states[-1]
        # A new loop receives only the JSON round trip of committed state.
        restored = ResponsesLoopState.model_validate_json(
            state.loop_state.model_dump_json()
        )
        events = [
            e
            async for e in ModelToolLoop(client=client, tool_registry=registry).run(
                model="contract-test",
                input=state.next_input,
                resume_state=restored.to_payload(),
                previous_response_id=state.previous_response_id,
                continuation_state=state.continuation_state,
                metadata={"run_id": context.request.run_id},
            )
        ]
    done = next(e for e in events if isinstance(e, RuntimeCompleted))
    terminal = RunCompletedEvent(
        run_id=context.request.run_id,
        sequence=20,
        output=_run_output(
            "Canonical answer.",
            run_id=context.request.run_id,
            session_id=context.request.session_id,
        ),
        rollout_response_items=tuple(
            i.model_dump(mode="json", exclude_none=True) for i in done.response_items
        ),
        final_response_identity=done.final_response_identity,
    )
    actor = SessionActor(
        context.request.session_id,
        owner_user_id="user",
        coordinator=object(),
        event_store=object(),
    )
    items = actor._completed_response_items(
        run_id=context.request.run_id, query="Active question.", events=[terminal]
    )
    records = [
        _rec(
            context.request.run_id,
            "context_checkpoint",
            checkpoints[0].model_dump(mode="json"),
        ),
        *[
            _rec(
                context.request.run_id,
                "response_item",
                i.model_dump(mode="json", exclude_none=True),
            )
            for i in items
        ],
        _rec(context.request.run_id, "emitted_event", terminal.model_dump(mode="json")),
    ]
    history = CanonicalChatTranscriptStore(records=tuple(records)).history_messages()
    contents = [i.get("content") for i in history]
    assert contents.count("Canonical answer.") == 1
    assert contents.count("Active question.") == (
        3 if steer_text == "Active question." else 1
    )
    assert contents.count("Earlier constraint.") == 1
    assert (
        sum(isinstance(c, str) and c.startswith(SUMMARY_PREFIX) for c in contents) == 1
    )
    # Compaction and final-response persistence are distinct frontiers.
    # Inspect the compaction transition itself, then verify the later final
    # checkpoint retains the response needed for a late steer continuation.
    assert states[0].compacted
    assert states[0].previous_response_id is None
    assert states[0].continuation_state is None
    assert len(states) == (1 if resume_after_compaction else 2)
    if not resume_after_compaction:
        assert not states[1].compacted
        assert states[1].previous_response_id == "final"
        assert states[1].continuation_state is None
        assert states[1].loop_state.current_compaction_window_id == (
            states[0].loop_state.current_compaction_window_id
        )
    assert client.create_calls[-1]["previous_response_id"] is None
    assert tool_calls == ["read-once"]
    assert contents.index("Earlier constraint.") < contents.index("Active question.")
    expected_occurrences = 3 if steer_text == "Active question." else 2
    assert contents.count(steer_text) == expected_occurrences
    steer_items = [i for i in items if getattr(i, "client_user_message_id", None)]
    assert [i.client_user_message_id for i in steer_items] == ["steer-1", "steer-2"]
    user_items = [i for i in items if getattr(i, "role", None) == "user"]
    active_index = next(
        i for i, item in enumerate(user_items) if item.content == "Active question."
    )
    steer_index = next(
        i
        for i, item in enumerate(user_items)
        if item.client_user_message_id == "steer-1"
    )
    assert active_index < steer_index
    for request in client.create_calls[1:]:
        assert [
            i["content"] for i in request["input"] if i.get("role") == "developer"
        ] == [memory_content]
        assert (
            sum(i.get("content") == steer_text for i in request["input"])
            == expected_occurrences
        )


def _empty_snapshot():
    return compile_tool_execution_snapshot(ToolRegistry(()))


@pytest.mark.asyncio
async def test_compaction_uses_the_same_rebound_history_as_the_provider(monkeypatch):
    import json

    from tests.test_evidence_followup_contract import _store, _target
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.compaction import policy_from_model_info
    from vestry.runtime.loop.context_assembly import ContextAssembler

    store, origin = _store()
    snapshot = _target(origin)
    context = _context(auto_compact_token_limit=1, query="Explain the prior result.")
    developer = (
        {
            "role": "developer",
            "content": [
                {
                    "type": "input_text",
                    "text": "Use the user's saved HKD reporting currency.",
                }
            ],
        },
    )
    catalog = execution._format_evidence_catalog(snapshot)
    expected = (
        ContextAssembler(
            system_prompt="System.",
            query=context.request.query,
            developer_context=developer,
            transcript_store=store,
            attribution_snapshot=snapshot,
        )
        .assemble()
        .provider_input()
    )
    expected.insert(1, {"role": "system", "content": catalog})
    plan = execution._transcript_compaction_plan(
        context=context,
        transcript_store=store,
        system_prompt="System.",
        evidence_catalog=catalog,
        developer_context=developer,
        attribution_snapshot=snapshot,
        policy=policy_from_model_info(context.provider.model_info, enabled=True),
    )
    assert plan.provider_input == expected
    assert plan.compactable_history == expected[3:-1]
    assert plan.verification_context == store.verification_context_for_replay()
    assert "answer_verification" in str(plan.compactable_history)
    tool_output = json.loads(
        next(
            item["output"]
            for item in plan.compactable_history
            if item.get("type") == "function_call_output"
        )
    )
    assert tool_output["evidence"][0]["ref"] == "v2"
    assert tool_output["evidence"][0]["value_marker"] == value_anchor(
        "v2", origin.evidence[0].display_value
    )
    assert "value" not in tool_output["evidence"][0]
    assert (
        plan.fixed_prefill_tokens
        == estimate_provider_input_budget(
            [*expected[:3], expected[-1]]
        ).estimated_tokens
    )

    checkpoints = []

    class EventStore:
        def __init__(self, **_kwargs):
            pass

        async def append_context_checkpoint(self, **kwargs):
            checkpoints.append(kwargs["checkpoint"])

    monkeypatch.setattr(execution, "ChatRunEventStore", EventStore)
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            context_compaction_enabled=True,
        ),
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System.",
    )
    compacted = await executor._compact_transcript_if_needed(
        context=context,
        transcript_store=store,
        session_id="session-compact",
        system_prompt="System.",
        evidence_catalog=catalog,
        developer_context=developer,
        attribution_snapshot=snapshot,
        tool_snapshot_id=_empty_snapshot().snapshot_id,
    )
    summary_input = context.provider.client.requests[0]["input"]
    assert summary_input == [
        *expected[:-1],
        {"role": "user", "content": SUMMARIZATION_PROMPT},
    ]
    assert len(checkpoints) == 1
    assert compacted.history_messages()[-1]["content"].startswith(SUMMARY_PREFIX)
    assert "unverified context" in str(compacted.verification_context_for_replay())
    assert "answer_verification" not in str(compacted.history_messages())
    assert checkpoints[0].verification_context == compacted.verification_context
    resumed_input = (
        ContextAssembler(
            system_prompt="System.", query="Continue.", transcript_store=compacted
        )
        .assemble()
        .provider_input()
    )
    assert resumed_input[-2] == compacted.verification_context_for_replay()[0]

    # Round-trip the durable checkpoint, then rebuild from canonical records.
    from tests.test_evidence_followup_contract import _record
    from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
    from vestry.runtime.transcript_items import ContextCheckpointItem

    checkpoint = checkpoints[0].model_copy(update={"created_for_run_id": origin.run_id})
    checkpoint = ContextCheckpointItem.model_validate_json(checkpoint.model_dump_json())
    restored = CanonicalChatTranscriptStore(
        records=(
            *store.records,
            _record("context_checkpoint", checkpoint.model_dump(mode="json"), 20),
        )
    )
    assert (
        restored.verification_context_for_replay()
        == compacted.verification_context_for_replay()
    )
    replay = (
        ContextAssembler(
            system_prompt="System.", query="Continue.", transcript_store=restored
        )
        .assemble()
        .provider_input()
    )
    assert sum("answer_verification" in str(item) for item in replay) == 1
    repeated_plan = execution._transcript_compaction_plan(
        context=context,
        transcript_store=restored,
        system_prompt="System.",
        evidence_catalog=catalog,
        developer_context=developer,
        attribution_snapshot=snapshot,
        policy=policy_from_model_info(context.provider.model_info, enabled=True),
    )
    assert (
        repeated_plan.verification_context
        == compacted.verification_context_for_replay()
    )
    assert "answer_verification" in str(repeated_plan.compactable_history)


def _frontier_tool_pool_request() -> dict[str, object]:
    return tool_pool_request_payload(ToolPoolRequest())


@pytest.mark.asyncio
async def test_pre_turn_budget_counts_advertised_schema_before_compaction(monkeypatch):
    from tests.test_model_tool_loop import _tool_snapshot
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.model_loop import ModelToolLoop

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    context = _context(context_window=1200, auto_compact_token_limit=1100)
    snapshot = _tool_snapshot({})
    loop = ModelToolLoop(client=context.provider.client, tool_registry=snapshot)
    # The response format consumes the same context window as the input.
    overhead = loop.request_overhead(
        text={
            "format": {
                "type": "json_schema",
                "name": "answer",
                "schema": {
                    "type": "string",
                    "description": "Required answer structure. " * 300,
                },
            }
        }
    )
    assert overhead.estimated_tokens > 1200
    with pytest.raises(ContextCompactionLimitError, match="canonical provider context"):
        await execution.AgentTurnExecutor(
            tool_registry=snapshot,
            memory_service=_FakeMemory(),
            system_prompt_builder=lambda **_: "System.",
        )._compact_transcript_if_needed(
            context=context,
            transcript_store=MessageTranscriptStore(messages=()),
            session_id=context.request.session_id,
            system_prompt="System.",
            attribution_snapshot=_attribution_snapshot(),
            tool_snapshot_id=snapshot.snapshot_id,
            request_overhead=overhead,
        )
    assert context.provider.client.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("usage_reported", [False, True])
@pytest.mark.parametrize("resumed", [False, True])
async def test_discovery_schema_growth_compacts_before_next_provider_request(
    monkeypatch, usage_reported, resumed
):
    from tests.test_model_tool_loop import _FakeResponsesClient, _runtime_tool_handler
    from vestry.infrastructure.clients.responses_types import ResponseToolCall
    from vestry.orchestrator.tool_contract import (
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    runtime_state = ToolRuntimeState()
    discovery_context = SimpleNamespace(catalog_revision="")

    @_runtime_tool_handler
    async def discover(_arguments):
        runtime_state.discovered_capabilities["large_read@1"] = DiscoveredCapability(
            tool_ref="large_read@1",
            schema_digest=deferred.schema_digest,
            catalog_revision=discovery_context.catalog_revision,
            discovered_at_turn=1,
            source="bm25",
        )
        return {"discovered": "large_read@1"}

    @_runtime_tool_handler
    async def unused(_arguments):
        raise AssertionError("discovered tools must not execute merely to budget them")

    def tool(name, handler, exposure, description):
        return ToolDef(
            name=name,
            handler=handler,
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            description_builder=description,
            catalog=ToolCatalogSpec(namespace="market", exposure=exposure),
            display=ToolDisplaySpec(capability_kind="read"),
        )

    deferred = replace(
        tool("large_read", unused, "searchable", "Read detailed records."),
        input_schema={
            "type": "object",
            "properties": {
                "criteria": {"type": "string", "description": "Details " * 1800}
            },
            "required": ["criteria"],
            "additionalProperties": False,
        },
    )
    snapshot = compile_tool_execution_snapshot(
        ToolRegistry((tool("discover", discover, "direct", "Discover."), deferred))
    )
    discovery_context.catalog_revision = snapshot.registry.discovery_catalog_revision
    context = _context(context_window=6000, auto_compact_token_limit=5000)
    service = execution.AgentTurnExecutor(
        tool_registry=snapshot,
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System.",
    )
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="discover-1", tool_name="discover", arguments="{}"
                ),
                ResponseCompleted(
                    response_id="before-discovery",
                    usage={"input_tokens": 5000, "output_tokens": 500},
                    usage_reported=usage_reported,
                ),
            ],
            [
                *assistant_message_events("Done."),
                ResponseCompleted(response_id="done", usage={}),
            ],
        ]
    )
    loop = ModelToolLoop(
        client=client, tool_registry=snapshot, tool_runtime_state=runtime_state
    )
    initial_input = [
        {"role": "system", "content": "System."},
        {"role": "assistant", "content": "Earlier completed work. " * 750},
        {"role": "user", "content": context.request.query},
    ]
    resume_state = (
        ResponsesLoopState.create(
            turn_index=1,
            compaction_initial_input=tuple(initial_input),
            compaction_prefill=CompactionPrefill(
                source="estimated",
                input_tokens=estimate_provider_input_budget(
                    initial_input, request_overhead=loop.request_overhead()
                ).estimated_tokens,
            ),
        ).to_payload()
        if resumed
        else None
    )
    observed = []

    async def compact(state):
        result = await service._compact_intent_frontier_if_needed(
            context=context,
            state=state,
            attribution_run=AttributionRun.open(
                run_id=context.request.run_id, session_id=context.request.session_id
            ),
            system_prompt="System.",
            tool_runtime_state=runtime_state,
        )
        observed.append((state, result))
        return result

    events = [
        event
        async for event in loop.run(
            model=context.provider.model,
            input=[] if resumed else initial_input,
            resume_state=resume_state,
            previous_response_id="saved" if resumed else None,
            metadata={"run_id": context.request.run_id, "provider": "xai"},
            frontier_compactor=compact,
        )
    ]
    assert any(isinstance(event, RuntimeCompleted) for event in events)
    assert len(observed) == (2 if resumed else 1)
    if resumed:
        assert observed[0][1] is None
    frontier, compacted = observed[-1]
    assert compacted is not None
    assert frontier.request_overhead.estimated_tokens > 3000
    if usage_reported:
        assert frontier.active_context_tokens > 6000
    else:
        assert frontier.active_context_tokens is None
    assert len(context.provider.client.requests) == 1
    assert client.create_calls[1]["previous_response_id"] is None
    assert len(client.create_calls[0]["tools"]) == 1
    assert len(client.create_calls[1]["tools"]) == 2
    assert (
        estimate_provider_input_budget(
            client.create_calls[1]["input"], request_overhead=loop.request_overhead()
        ).estimated_tokens
        < 6000
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("full_replay", [False, True])
@pytest.mark.parametrize("commit_fails", [False, True])
async def test_resume_preflight_uses_explicit_projection_and_commits_before_dispatch(
    monkeypatch, full_replay, commit_fails
):
    import copy

    from tests.test_model_tool_loop import _FakeResponsesClient
    from vestry.orchestrator.tool_contract import (
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.loop.models import PendingTurnInput
    from vestry.runtime.transcript_items import (
        provider_input_from_response_items,
        response_item_from_message,
        validate_response_item,
    )

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )

    async def read(_arguments, *, call_id):
        del call_id
        raise AssertionError("a committed read must not execute during resume")

    tool = ToolDef(
        name="read",
        handler=read,
        input_schema={
            "type": "object",
            "properties": {
                "criteria": {"type": "string", "description": "Details " * 1800}
            },
            "required": ["criteria"],
            "additionalProperties": False,
        },
        description_builder="Read records.",
        catalog=ToolCatalogSpec(namespace="market", exposure="searchable"),
        display=ToolDisplaySpec(capability_kind="read"),
    )
    discovery = replace(
        tool,
        name="discover",
        description_builder="Discover tools.",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        catalog=ToolCatalogSpec(namespace="market", exposure="direct"),
    )
    snapshot = compile_tool_execution_snapshot(ToolRegistry((discovery, tool)))
    runtime_state = ToolRuntimeState(
        discovered_capabilities={
            "read@1": DiscoveredCapability(
                tool_ref="read@1",
                schema_digest=tool.schema_digest,
                catalog_revision=snapshot.registry.discovery_catalog_revision,
                discovered_at_turn=0,
                source="bm25",
            )
        }
    )
    context = _context(context_window=6000, auto_compact_token_limit=5000)
    history = [
        {"role": "system", "content": "System."},
        {
            "role": "user" if full_replay else "assistant",
            "content": (SUMMARY_PREFIX + "\n" if full_replay else "")
            + "Earlier work. " * 1400,
        },
        {"role": "user", "content": context.request.query},
    ]
    if full_replay:
        response_items = tuple(
            response_item_from_message(
                role=item["role"],
                content=item["content"],
                run_id=context.request.run_id,
            ).model_dump(mode="json", exclude_none=True)
            for item in history
        )
        next_input = provider_input_from_response_items(
            validate_response_item(item) for item in response_items
        )
    else:
        response_items = (
            {
                "type": "function_call",
                "call_id": "completed-read",
                "wire_tool_name": "read",
                "effective_tool_name": "read",
                "tool_ref": "read@1",
                "arguments": "{}",
            },
            {
                "type": "function_call_output",
                "call_id": "completed-read",
                "output": "SAVED_READ_RECEIPT",
            },
        )
        next_input = [
            {
                "type": "function_call_output",
                "call_id": "completed-read",
                "output": "SAVED_READ_RECEIPT",
            }
        ]
    persisted = {
        "prepared_outputs": next_input,
        "previous_response_id": None if full_replay else "saved-response",
        "continuation_state": None,
        "compacted": full_replay,
        "frontier_index": 9,
        "loop_state": ResponsesLoopState.create(
            turn_index=2,
            response_items=response_items,
            compaction_initial_input=() if full_replay else tuple(history),
            compaction_prefill=CompactionPrefill(
                source="server_observed", input_tokens=5000
            ),
        ).to_payload(),
    }
    original = copy.deepcopy(persisted)
    loop_input = execution._loop_input_from_resume(persisted)
    assert loop_input.full_context_replay is full_replay
    # Fresh attribution context is an explicit system input, not a reason to
    # deduplicate user text or lose the saved replacement's input semantics.
    loop_input.items.insert(1, {"role": "system", "content": "Fresh evidence catalog."})
    committed = []

    class Client(_FakeResponsesClient):
        async def create(self, **kwargs):
            assert len(committed) == 1
            return await super().create(**kwargs)

    client = Client(
        streams=[
            [
                *assistant_message_events("Done."),
                ResponseCompleted(response_id="done", usage={}),
            ]
        ]
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=snapshot,
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System.",
    )
    pending = [
        PendingTurnInput(
            client_user_message_id="distinct-steer",
            input=({"type": "text", "text": context.request.query},),
        )
    ]

    async def drain():
        return (pending.pop(),) if pending else ()

    async def compact(state):
        return await executor._compact_intent_frontier_if_needed(
            context=context,
            state=state,
            tool_runtime_state=runtime_state,
            attribution_run=AttributionRun.open(
                run_id=context.request.run_id, session_id=context.request.session_id
            ),
            system_prompt="System.",
        )

    async def commit(state):
        if not committed:
            assert state.compacted
            assert state.frontier_index == 10
            assert state.loop_state.turn_index == 2
            if commit_fails:
                raise RuntimeError("checkpoint unavailable")
        else:
            assert state.frontier_index == 11
            assert state.loop_state.turn_index == 3
        assert state.loop_state.frontier_revision == state.frontier_index
        committed.append(state)

    async def run():
        return [
            event
            async for event in ModelToolLoop(
                client=client, tool_registry=snapshot, tool_runtime_state=runtime_state
            ).run(
                model=context.provider.model,
                input=loop_input.items,
                resume_state=loop_input.loop_state,
                previous_response_id=loop_input.previous_response_id,
                full_context_replay=loop_input.full_context_replay,
            resume_frontier_index=loop_input.frontier_index,
                metadata={"run_id": context.request.run_id, "provider": "xai"},
                pending_input_source=drain,
                frontier_compactor=compact,
                frontier_checkpoint_sink=commit,
            )
        ]

    if commit_fails:
        with pytest.raises(RuntimeError, match="checkpoint unavailable"):
            await run()
        assert client.create_calls == []
        assert committed == []
    else:
        await run()
        assert len(client.create_calls) == 1
        assert client.create_calls[0]["previous_response_id"] is None
        restored_messages = [
            item.model_dump(mode="json", exclude_none=True)
            for item in committed[0].loop_state.response_items
        ]
        assert (
            sum(
                item.get("client_user_message_id") == "distinct-steer"
                for item in restored_messages
            )
            == 1
        )
        # Identical wording has two real message identities and survives twice.
        assert (
            sum(
                item.get("content") == context.request.query
                for item in restored_messages
            )
            == 2
        )
    assert persisted == original
    assert len(context.provider.client.requests) == 1
    summarized = str(context.provider.client.requests[0]["input"])
    assert summarized.count("Earlier work.") == 1400
    assert summarized.count("Fresh evidence catalog.") == 1
    if not full_replay:
        assert summarized.count("SAVED_READ_RECEIPT") == 1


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
    async def latest_chat_artifact(self, **_kwargs):
        return None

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
        tool_pool_request=TurnContextSnapshot.from_turn_request(
            request
        ).tool_pool_request(),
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

    class _FakeModelToolLoop(execution.ModelToolLoop):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)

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
            financial_missions_enabled=False,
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
        if isinstance(event, WorkActivityEvent)
        and event.activity_key == "context_compaction"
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
            tool_snapshot_id=_empty_snapshot().snapshot_id,
            publish_compaction_activity=lambda status, window_id, metadata: (
                activities.append((status, window_id, dict(metadata)))
            ),
        )

    assert [activity[0] for activity in activities] == ["started", "failed"]
    assert activities[0][1] == activities[1][1]


@pytest.mark.asyncio
async def test_intent_frontier_compaction_preserves_oversized_tool_payload(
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
    assert result.checkpoint.capsule.rewritten_tool_outputs == 0
    assert result.checkpoint.capsule.omitted_tool_output_bytes == 0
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
    assert compacted_output["output"] == "x" * 600_000
    assert estimate_provider_input_budget(compact_input).estimated_tokens > 120_000
    assert state.next_input[0]["output"] == "x" * 600_000
    assert request["extra_body"] is None
    assert request["stream"] is True
    assert request["max_output_tokens"] is None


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
    attribution_run.ingest_tool_result(
        call_id="unused-read",
        tool_name="large_tool",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="UNREFERENCED_LEDGER_SENTINEL",
                display_value="unused detail " * 10000,
                source_revision="unused-revision",
                locator="unused.rows",
            ),
        ),
    )
    state = replace(
        state,
        loop_state=state.loop_state.updated(
            visible_evidence_ids=tuple(
                item.evidence_id for item in attribution_run.freeze().evidence
            )
        ),
    )

    async def summarize(**_kwargs):
        return "Merchant spend remains relevant [cite:v1]."

    monkeypatch.setattr(service, "_summarize_for_compaction", summarize)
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
    assert "UNREFERENCED_LEDGER_SENTINEL" not in serialized
    assert len(attribution_run.freeze().evidence) == 2
    assert "LATEST_EVIDENCE_SENTINEL" not in serialized
    assert "Last 90 days merchant spend" in serialized
    assert serialized.count("Last 90 days merchant spend") == 1
    assert "ref=v1; value_marker=" in serialized
    assert attribution_run.freeze().evidence[0].display_value in serialized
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
                    "run_id": context.request.run_id,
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
    assert "base_currency" not in rendered
    exposed = response_registry.provider_tools(
        tuple(runtime_state.discovered_capabilities)
    )
    assert exposed[0]["parameters"] == tool_def.input_schema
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
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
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


@pytest.mark.asyncio
async def test_frontier_under_server_budget_does_not_rebuild_history(monkeypatch):
    from vestry.runtime.loop import execution
    from vestry.runtime.transcript_items import response_item_from_message

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System.",
    )
    state = IntentFrontierState(
        frontier_index=50,
        provider_model="grok-test",
        previous_response_id="response-50",
        continuation_state=None,
        next_input=[],
        tool_snapshot_id=_empty_snapshot().snapshot_id,
        tool_pool_request=_frontier_tool_pool_request(),
        active_context_tokens=2000,
        loop_state=ResponsesLoopState.create(
            response_items=tuple(
                response_item_from_message(
                    role="assistant", content="historical " * 100
                )
                for _ in range(50)
            ),
            compaction_prefill=CompactionPrefill(
                source="server_observed", input_tokens=1000
            ),
        ),
    )

    def unexpected(*_args, **_kwargs):
        raise AssertionError(
            "a below-threshold frontier must not project/validate/serialize history"
        )

    monkeypatch.setattr(execution, "validate_response_item", unexpected)
    monkeypatch.setattr(execution, "estimate_provider_input_budget", unexpected)
    assert (
        await service._compact_intent_frontier_if_needed(
            context=_context(),
            state=state,
            attribution_run=AttributionRun.open(
                run_id="run-compact", session_id="session-compact"
            ),
            system_prompt="System.",
        )
        is None
    )


@pytest.mark.asyncio
async def test_compaction_verification_working_set_stays_bounded_across_cycles(
    monkeypatch,
):
    from tests.test_evidence_followup_contract import _store, _target
    from vestry.runtime.loop import execution

    store, origin = _store()
    snapshot = _target(origin)
    checkpoints = []

    class EventStore:
        def __init__(self, **_kwargs):
            pass

        async def append_context_checkpoint(self, **kwargs):
            checkpoints.append(kwargs["checkpoint"])

    monkeypatch.setattr(execution, "ChatRunEventStore", EventStore)
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System.",
    )
    summary_calls = []
    limitation = "The reopening date remains unsupported; confirm it with the source."

    async def summarize(**kwargs):
        summary_calls.append(kwargs["messages"])
        # Concrete retained constraints travel in the handoff, while obsolete
        # answer payloads and unrelated evidence need not remain model-visible.
        if len(summary_calls) == 1:
            assert "answer_verification" in str(kwargs["messages"])
        else:
            assert limitation in str(kwargs["messages"])
            assert "unverified context" in str(kwargs["messages"])
        return limitation + " Current balance: [value:v1]."

    monkeypatch.setattr(service, "_summarize_for_compaction", summarize)
    sizes = []
    for _ in range(12):
        store = await service._compact_transcript_if_needed(
            context=_context(auto_compact_token_limit=1),
            transcript_store=store,
            session_id="session-compact",
            system_prompt="System.",
            evidence_catalog=execution._format_evidence_catalog(snapshot),
            attribution_snapshot=snapshot,
            tool_snapshot_id=_empty_snapshot().snapshot_id,
        )
        verification = store.verification_context_for_replay()
        assert len(verification) == 1
        assert "unverified context" in verification[0]["content"]
        assert limitation in str(store.history_messages())
        sizes.append(len(str(verification)))
        assert len(store.latest_context_checkpoint().capsule.evidence_ids) == 1
    assert len(checkpoints) == 12
    assert len(set(sizes)) == 1
    assert "Unsupported, contradicted or pending claims" in SUMMARIZATION_PROMPT
    assert len(snapshot.evidence) == 2  # full proof archive has not been pruned


@pytest.mark.asyncio
async def test_provider_rejection_forces_next_turn_compaction_below_estimate(
    monkeypatch,
):
    from tests.test_context_assembly import _committed, _rec
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(context_compaction_enabled=True),
    )
    checkpoints = []

    class EventStore:
        def __init__(self, **_kwargs):
            pass

        async def append_context_checkpoint(self, **kwargs):
            checkpoints.append(kwargs["checkpoint"])

    monkeypatch.setattr(execution, "ChatRunEventStore", EventStore)
    store = CanonicalChatTranscriptStore(
        records=(
            *_committed("older", "Small prompt.", "Short answer."),
            _rec(
                "failed",
                "context_window_exceeded",
                {"provider": "xai", "model": "grok-test"},
            ),
        )
    )
    service = execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        memory_service=_FakeMemory(),
        system_prompt_builder=lambda **_: "System.",
    )
    context = _context()
    result = await service._compact_transcript_if_needed(
        context=context,
        transcript_store=store,
        session_id="session-compact",
        system_prompt="System.",
        attribution_snapshot=_attribution_snapshot(),
        tool_snapshot_id=_empty_snapshot().snapshot_id,
    )
    assert len(context.provider.client.requests) == 1
    assert result is not store
    assert checkpoints[0].capsule.input_tokens_before < 1000


@pytest.mark.asyncio
@pytest.mark.parametrize("with_proof", [False, True])
async def test_chart_edit_reads_archived_artifact_outside_model_checkpoint(
    monkeypatch, with_proof
):
    from tests.test_chat_model_context_window import _checkpoint, _record
    from tests.test_evidence_followup_contract import _store
    from tests.test_vestry_loop_lifecycle import _artifact
    from vestry.genui import composer
    from vestry.genui.contracts import MIME
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.context_assembly import (
        CanonicalChatTranscriptStore,
        _rollout_records_from_protocol,
    )
    from vestry.runtime.loop.model_loop import RuntimeCompleted, RuntimeTextDelta

    _, archived_snapshot = _store()
    archived_snapshot = archived_snapshot.model_copy(
        update={"session_id": "session-compact"}
    )
    evidence_ids = (archived_snapshot.evidence[0].evidence_id,) if with_proof else ()
    archived_chart = _artifact().model_copy(
        update={"mime": MIME, "evidence_ids": evidence_ids}
    )
    store = CanonicalChatTranscriptStore(
        records=_rollout_records_from_protocol(
            (_record(1000, "summary", "context_checkpoint", _checkpoint("summary")),)
        )
    )
    assert store.latest_artifact(MIME) is None
    reads = []
    composed_with = []
    proof_reads = []

    class Memory(_FakeMemory):
        async def latest_chat_artifact(self, **kwargs):
            reads.append(kwargs)
            return archived_chart

        async def load_chat_artifact_evidence(self, **kwargs):
            proof_reads.append(kwargs)
            return archived_snapshot

    class Loop(execution.ModelToolLoop):
        def __init__(self, **_kwargs):
            super().__init__(**_kwargs)

        async def run(self, **_kwargs):
            yield RuntimeTextDelta(text="Use a line chart.")
            yield RuntimeCompleted(
                response_id="chart-answer",
                usage={},
                final_response_identity={
                    "response_id": "chart-answer",
                    "item_id": "chart-final",
                    "output_index": 0,
                    "provider_turn": 0,
                    "phase": "final_answer",
                },
            )

    async def transcript(**_kwargs):
        return store

    async def compose(**kwargs):
        composed_with.append(kwargs["previous_artifact"])
        assert (
            tuple(item.evidence_id for item in kwargs["snapshot"].evidence)
            == evidence_ids
        )
        for artifact in ():
            yield artifact

    monkeypatch.setattr(execution, "_build_transcript_store", transcript)
    monkeypatch.setattr(execution, "ModelToolLoop", Loop)
    monkeypatch.setattr(composer, "compose_answer", compose)
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(
            financial_missions_enabled=False,
            context_compaction_enabled=True,
        ),
    )
    await execution.AgentTurnExecutor(
        tool_registry=_empty_snapshot(),
        memory_service=Memory(),
        system_prompt_builder=lambda **_: "System.",
    )(_context(query="Change the previous chart to a line chart."))
    assert composed_with == [archived_chart]
    assert reads == [
        {
            "session_id": "session-compact",
            "user_id": "dev-token",
            "mime": MIME,
            "exclude_run_id": "run-compact",
        }
    ]

    assert len(proof_reads) == int(with_proof)
    if with_proof:
        assert proof_reads[0] == {
            "session_id": "session-compact",
            "user_id": "dev-token",
            "artifact_id": archived_chart.artifact_id,
        }
