from __future__ import annotations

from dataclasses import replace

import pytest

from vestry.orchestrator.tool_contract import ExecutionMode, ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot


def _final_identity(response_id: str) -> dict[str, object]:
    return {
        "response_id": response_id,
        "item_id": f"{response_id}:message",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


async def _unused_handler(_arguments):
    raise AssertionError("timeline fixture must not execute tools")


def _snapshot(*names: str):
    return compile_tool_execution_snapshot(
        ToolRegistry(
            tuple(
                ToolDef(
                    name=name,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    handler=_unused_handler,
                    description_builder=f"Test fixture for {name}.",
                    display=ToolDisplaySpec(capability_kind="analysis"),
                )
                for name in names
            )
        )
    )


def _resolved_provider():
    from vestry.runtime.providers.contracts import (
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    return ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=object(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )


def _financial_mission_projection(
    mission_id: str,
    *,
    objective: str,
) -> dict[str, object]:
    return {
        "mission": {
            "id": mission_id,
            "user_id": "user-1",
            "ledger_id": "00000000-0000-0000-0000-000000000002",
            "origin_session_id": "session-commentary-node",
            "objective": objective,
            "acceptance_clauses": (),
            "outcome_evaluation_plan": {"clause_ids": ()},
            "status": "active",
            "active_ledger_revision": 1,
            "token_budget": None,
            "tokens_used": 0,
            "deadline_at": None,
            "version": 1,
            "completed_at": None,
            "created_at": "2026-08-28T00:00:00Z",
            "updated_at": "2026-08-28T00:00:00Z",
        },
        "nodes": (),
        "edges": (),
        "resources": (),
    }


def _turn_context():
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.event_stream import RunEventEmitter
    from vestry.runtime.loop.models import TurnExecutionContext, TurnRequest
    from vestry.runtime.providers.contracts import ProviderName

    request = TurnRequest(
        run_id="run-commentary-node",
        query="Analyze my finances",
        provider=ProviderName.XAI,
    )
    return TurnExecutionContext(
        request=request,
        tool_pool_request=TurnContextSnapshot.from_turn_request(
            request
        ).tool_pool_request(),
        provider=_resolved_provider(),
        emitter=RunEventEmitter(run_id="run-commentary-node"),
    )


@pytest.mark.asyncio
async def test_financial_mission_board_update_uses_same_turn_accepted_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.config import get_settings

    monkeypatch.setattr(get_settings(), "financial_missions_enabled", True)

    from vestry.orchestrator.mission_tool_names import (
        FINANCIAL_MISSION_MANAGE_TOOL_NAME,
        FINANCIAL_MISSION_QUERY_TOOL_NAME,
    )
    from vestry.runtime import FinancialMissionUpdatedEvent, ToolResultEvent
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )

    accepted_mission_id = "00000000-0000-0000-0000-000000000001"
    previous_mission_id = "00000000-0000-0000-0000-000000000009"
    accepted_projection = _financial_mission_projection(
        accepted_mission_id,
        objective="Analyze my finances",
    )
    previous_projection = _financial_mission_projection(
        previous_mission_id,
        objective="Previous objective",
    )

    async def _query(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "action": "by_session",
            "availability": "available",
            "summary": "Loaded the previous Mission.",
            "mission": previous_projection,
        }

    async def _manage(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "action": "create",
            "summary": "Created the current Mission.",
            "mission": accepted_projection,
            "event": {"seq": 1},
        }

    tool_registry = compile_tool_execution_snapshot(
        ToolRegistry(
            (
                ToolDef(
                    name=FINANCIAL_MISSION_QUERY_TOOL_NAME,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    handler=_query,
                    description_builder="Query the Mission for this Chat.",
                    display=ToolDisplaySpec(capability_kind="read"),
                ),
                ToolDef(
                    name=FINANCIAL_MISSION_MANAGE_TOOL_NAME,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    handler=_manage,
                    description_builder="Create the Mission for this Chat.",
                    display=ToolDisplaySpec(capability_kind="action"),
                ),
            )
        )
    )

    class _FakeModelToolLoop:
        def __init__(self, *, tool_registry, **_kwargs: object) -> None:
            self._handlers = tool_registry.handlers

        async def run(self, **_kwargs: object):
            query_outcome = await self._handlers[FINANCIAL_MISSION_QUERY_TOOL_NAME](
                {"action": "by_session"}, call_id="call-mission-query"
            )
            yield RuntimeToolEnd(
                call_id="call-mission-query",
                tool_name=FINANCIAL_MISSION_QUERY_TOOL_NAME,
                is_native=False,
                summary=query_outcome.summary,
                output=query_outcome.public_payload(),
                outcome=query_outcome,
                duration_ms=1,
            )
            manage_outcome = await self._handlers[FINANCIAL_MISSION_MANAGE_TOOL_NAME](
                {
                    "action": "create",
                    "objective": "Analyze my finances",
                    "graph": {"nodes": (), "edges": ()},
                },
                call_id="call-mission-create",
            )
            yield RuntimeToolEnd(
                call_id="call-mission-create",
                tool_name=FINANCIAL_MISSION_MANAGE_TOOL_NAME,
                is_native=False,
                summary=manage_outcome.summary,
                output=manage_outcome.public_payload(),
                outcome=manage_outcome,
                duration_ms=2,
            )
            yield RuntimeTextDelta(text="Evidence-backed answer.")
            yield RuntimeCompleted(
                response_id="resp-final",
                usage={},
                final_response_identity=_final_identity("resp-final"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )
    original = _turn_context()
    context = replace(
        original,
        request=replace(
            original.request,
            session_id="session-commentary-node",
            metadata={
                **dict(original.request.metadata),
                "financial_mission_mode": "required",
                "active_ledger_id": "00000000-0000-0000-0000-000000000002",
            },
        ),
    )

    executor = AgentTurnExecutor(
        tool_registry=tool_registry,
        system_prompt_builder=lambda **_: "You are helpful.",
    )
    context = replace(
        context,
        tool_pool_request=await executor.prepare_tool_pool(
            context.request, context.provider
        ),
    )
    await executor(context)

    mission_timeline = [
        event
        for event in context.emitter.events
        if isinstance(event, ToolResultEvent | FinancialMissionUpdatedEvent)
    ]
    assert [type(event) for event in mission_timeline] == [
        ToolResultEvent,
        ToolResultEvent,
        FinancialMissionUpdatedEvent,
    ]
    update = mission_timeline[-1]
    assert isinstance(update, FinancialMissionUpdatedEvent)
    assert update.node == "mission"
    assert update.cause_call_id == "call-mission-create"
    assert update.mission["mission"]["id"] == accepted_mission_id
    assert all(
        not isinstance(event, FinancialMissionUpdatedEvent)
        or event.mission["mission"]["id"] != previous_mission_id
        for event in context.emitter.events
    )


@pytest.mark.asyncio
async def test_agent_turn_ignores_legacy_revision_state_and_runs_one_normal_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.runtime import TokenUsage
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.runtime.loop.models import AgentOutcome

    captured_run_kwargs: dict[str, object] = {}

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **kwargs: object):
            captured_run_kwargs.update(kwargs)
            yield RuntimeTextDelta(text="Lydia appears frequently.")
            yield RuntimeCompleted(
                response_id="resp-revision",
                usage={"input_tokens": 3, "output_tokens": 2},
                final_response_identity=_final_identity("resp-revision"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    snapshot = AttributionRun.open(
        run_id="run-commentary-node",
        session_id="session-commentary-node",
    ).freeze()
    context = replace(
        _turn_context(),
        rollout_response_items=({"type": "function_call", "call_id": "call-ledger"},),
    )
    service = AgentTurnExecutor(
        tool_registry=_snapshot("ledger_transactions_query"),
        system_prompt_builder=lambda **_: "You are helpful.",
    )

    result = await service(context)

    assert "tools" not in captured_run_kwargs
    assert "tool_choice" not in captured_run_kwargs
    assert "max_tool_calls" not in captured_run_kwargs
    loop_input = captured_run_kwargs["input"]
    assert isinstance(loop_input, list)
    assert all(
        item.get("content") != "Lydia appears in 4 recent transactions."
        for item in loop_input
    )
    assert all(
        "Do not call tools" not in str(item.get("content")) for item in loop_input
    )
    assert isinstance(result, AgentOutcome)
    assert result.attribution_snapshot != snapshot
    assert result.tool_runtime_state is None
    assert result.usage == TokenUsage(
        input_tokens=3,
        output_tokens=2,
    )
    assert result.rollout_response_items == ()


@pytest.mark.asyncio
async def test_agent_turn_projects_runtime_work_update_as_distinct_public_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime import WorkUpdateEvent
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeWorkUpdate,
    )

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **_kwargs: object):
            yield RuntimeWorkUpdate(
                item_id="run-commentary-node:work:provider-turn:0",
                provider_turn=0,
                state="working",
                label_key="working",
                related_call_ids=("call-1",),
            )
            yield RuntimeTextDelta(text="Done.")
            yield RuntimeCompleted(
                response_id="resp-final",
                usage={},
                final_response_identity=_final_identity("resp-final"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    context = _turn_context()
    await AgentTurnExecutor(
        tool_registry=_snapshot(),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(context)

    update = next(
        event for event in context.emitter.events if isinstance(event, WorkUpdateEvent)
    )
    expected_sequence = context.emitter.events.index(update)
    assert update.sequence == expected_sequence
    assert update.model_dump(mode="json", exclude_none=True) == {
        "event": "work_update",
        "run_id": "run-commentary-node",
        "sequence": expected_sequence,
        "node": "agent",
        "item_id": "run-commentary-node:work:provider-turn:0",
        "provider_turn": 0,
        "state": "working",
        "label_key": "working",
        "related_call_ids": ["call-1"],
        "source": "runtime_policy",
    }


@pytest.mark.asyncio
async def test_agent_turn_emits_commentary_between_tools_but_buffers_only_final_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime import (
        AssistantMessageDeltaEvent,
        AssistantMessageEvent,
        AssistantMessageStartedEvent,
        ToolCallEvent,
        ToolResultEvent,
    )
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolExecutionGroup,
        RuntimeToolStart,
    )

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **_kwargs: object):
            first_output = {
                "summary": "First check complete",
                "_artifacts": [
                    {
                        "schema_version": 2,
                        "artifact_id": "cell-1:table-1",
                        "kind": "table",
                        "name": "table.json",
                        "mime": "application/json",
                        "sha256": (
                            "1633902c6cbba5e7770dbed172df754a25078bb76efe1f23474edc87f1a47655"
                        ),
                        "byte_length": 11,
                        "content": {"kind": "inline", "data": {"rows": []}},
                        "source_ids": [],
                        "evidence_ids": [],
                        "derivation_ids": [],
                    }
                ],
            }
            yield RuntimeAssistantMessageStart(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                output_index=0,
            )
            yield RuntimeAssistantMessageDelta(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                text="I'll inspect ",
                output_index=0,
            )
            yield RuntimeAssistantMessageDelta(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                text="the ledger first.",
                output_index=0,
            )
            yield RuntimeAssistantMessage(
                item_id="resp-1:assistant:commentary",
                phase="commentary",
                text="I'll inspect the ledger first.",
                output_index=0,
            )
            yield RuntimeToolStart(
                call_id="call-1",
                tool_name="first_tool",
                is_native=False,
                arguments={},
                execution_group=RuntimeToolExecutionGroup(
                    id="tool-group:call-1",
                    mode="parallel",
                    index=0,
                    size=2,
                ),
            )
            yield RuntimeToolEnd(
                call_id="call-1",
                tool_name="first_tool",
                is_native=False,
                summary="First check complete",
                output=first_output,
                outcome=ToolOutcome.succeeded_result(
                    tool_name="first_tool",
                    output=first_output,
                    execution_mode=ExecutionMode.READ,
                ),
                duration_ms=2,
                execution_group=RuntimeToolExecutionGroup(
                    id="tool-group:call-1",
                    mode="parallel",
                    index=0,
                    size=2,
                ),
            )
            yield RuntimeAssistantMessage(
                item_id="resp-2:assistant:commentary",
                phase="commentary",
                text="That check is complete; I'll verify the forecast.",
            )
            yield RuntimeToolStart(
                call_id="call-2",
                tool_name="second_tool",
                is_native=False,
                arguments={},
            )
            yield RuntimeToolEnd(
                call_id="call-2",
                tool_name="second_tool",
                is_native=False,
                summary="Second check complete",
                output={"summary": "Second check complete"},
                outcome=ToolOutcome.succeeded_result(
                    tool_name="second_tool",
                    output={"summary": "Second check complete"},
                    execution_mode=ExecutionMode.READ,
                ),
                duration_ms=3,
            )
            yield RuntimeTextDelta(text="Final ")
            yield RuntimeTextDelta(text="verified answer.")
            yield RuntimeCompleted(
                response_id="resp-final",
                usage={"input_tokens": 1, "output_tokens": 2},
                final_response_identity=_final_identity("resp-final"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    context = _turn_context()
    result = await AgentTurnExecutor(
        tool_registry=_snapshot("first_tool", "second_tool"),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(context)

    timeline_events = [
        event
        for event in context.emitter.events
        if isinstance(
            event,
            (
                AssistantMessageStartedEvent,
                AssistantMessageDeltaEvent,
                AssistantMessageEvent,
                ToolCallEvent,
                ToolResultEvent,
            ),
        )
    ]
    assert [type(event) for event in timeline_events] == [
        AssistantMessageStartedEvent,
        AssistantMessageDeltaEvent,
        AssistantMessageDeltaEvent,
        AssistantMessageEvent,
        ToolCallEvent,
        ToolResultEvent,
        AssistantMessageEvent,
        ToolCallEvent,
        ToolResultEvent,
    ]
    tool_result_events = [
        event for event in timeline_events if isinstance(event, ToolResultEvent)
    ]
    assert [artifact.artifact_id for artifact in tool_result_events[0].artifacts] == [
        "cell-1:table-1"
    ]
    assert [artifact.artifact_id for artifact in result.artifacts] == ["cell-1:table-1"]
    assert [
        event.text
        for event in timeline_events
        if isinstance(event, AssistantMessageEvent)
    ] == [
        "I'll inspect the ledger first.",
        "That check is complete; I'll verify the forecast.",
    ]
    first_lifecycle = timeline_events[:4]
    assert {event.item_id for event in first_lifecycle} == {
        "resp-1:assistant:commentary"
    }
    first_sequence = first_lifecycle[0].sequence
    assert [event.sequence for event in first_lifecycle] == list(
        range(first_sequence, first_sequence + 4)
    )
    first_call = next(
        event
        for event in timeline_events
        if isinstance(event, ToolCallEvent) and event.call_id == "call-1"
    )
    first_result = next(
        event
        for event in timeline_events
        if isinstance(event, ToolResultEvent) and event.call_id == "call-1"
    )
    assert first_call.execution_group == first_result.execution_group
    assert first_call.execution_group is not None
    assert first_call.execution_group.model_dump(mode="json") == {
        "id": "tool-group:call-1",
        "mode": "parallel",
        "index": 0,
        "size": 2,
    }
    assert result.draft_markdown == "Final verified answer."
    assert result.attribution_snapshot is not None
    assert "inspect the ledger" not in result.draft_markdown


@pytest.mark.asyncio
async def test_analysis_exec_wait_repeated_terminal_merges_artifact_lineage_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )

    immutable_artifact = {
        "schema_version": 2,
        "artifact_id": "cell-1:table-1",
        "kind": "text",
        "name": "analysis.txt",
        "mime": "text/plain",
        "sha256": "106c4202d3d02a3ff34000f19889ac489e6a40f2ee68ea9e3984633ab059dd4d",
        "byte_length": 6,
        "content": {"kind": "inline", "data": "same"},
    }
    terminal_outputs = (
        (
            "analysis_exec",
            {
                **immutable_artifact,
                "source_ids": ["source-b"],
                "evidence_ids": ["evidence-a"],
                "derivation_ids": [],
            },
        ),
        (
            "analysis_write",
            {
                **immutable_artifact,
                "source_ids": ["source-a"],
                "evidence_ids": ["evidence-b"],
                "derivation_ids": ["formula-b"],
            },
        ),
        (
            "analysis_write",
            {
                **immutable_artifact,
                "source_ids": ["source-b"],
                "evidence_ids": ["evidence-a"],
                "derivation_ids": ["formula-a"],
            },
        ),
    )

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            return None

        async def run(self, **_kwargs: object):
            for index, (tool_name, artifact) in enumerate(terminal_outputs, start=1):
                output = {"status": "succeeded", "_artifacts": [artifact]}
                yield RuntimeToolEnd(
                    call_id=f"call-{index}",
                    tool_name=tool_name,
                    is_native=False,
                    summary="Analysis complete",
                    output=output,
                    outcome=ToolOutcome.succeeded_result(
                        tool_name=tool_name,
                        output=output,
                        execution_mode=ExecutionMode.READ,
                    ),
                    duration_ms=1,
                )
            yield RuntimeTextDelta(text="Analysis complete.")
            yield RuntimeCompleted(
                response_id="resp-final",
                usage={"input_tokens": 1, "output_tokens": 2},
                final_response_identity=_final_identity("resp-final"),
            )

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    result = await AgentTurnExecutor(
        tool_registry=_snapshot("analysis_exec", "analysis_write"),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(_turn_context())

    assert len(result.artifacts) == 1
    artifact = result.artifacts[0]
    assert artifact.artifact_id == "cell-1:table-1"
    assert artifact.source_ids == ("source-a", "source-b")
    assert artifact.evidence_ids == ("evidence-a", "evidence-b")
    assert artifact.derivation_ids == ("formula-a", "formula-b")
