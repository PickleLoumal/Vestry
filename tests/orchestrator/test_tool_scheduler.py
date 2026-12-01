from __future__ import annotations

import asyncio
import json

import pytest

from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState


def _buffered_call(
    *,
    index: int,
    call_id: str,
    tool_name: str,
    handler,
    arguments: dict[str, object] | None = None,
    permission: PermissionDecision | None = None,
    serial_resource: str | None = None,
    interrupt_behavior: str = "block",
    deadline_seconds: float | None = None,
    prepare_permission_matcher=None,
    execution_mode: ExecutionMode = ExecutionMode.READ,
    permission_class: str = "read",
    results: ToolResultSpec | None = None,
):
    from vestry.orchestrator.tool_scheduler import BufferedToolCall

    return BufferedToolCall(
        index=index,
        call_id=call_id,
        wire_tool_name=tool_name,
        effective_tool_name=tool_name,
        tool_ref=f"{tool_name}@1",
        arguments={} if arguments is None else arguments,
        tool_def=ToolDef(
            name=tool_name,
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            handler=handler,
            description_builder=f"Run {tool_name}.",
            runtime=ToolRuntimeSpec(execution_mode=execution_mode),
            semantics=ToolSemanticsSpec(
                interrupt_behavior=interrupt_behavior,  # type: ignore[arg-type]
                deadline_seconds=deadline_seconds,
            ),
            permissions=ToolPermissionSpec(
                prepare_permission_matcher=prepare_permission_matcher
            ),
            catalog=ToolCatalogSpec(
                permission_class=permission_class,  # type: ignore[arg-type]
            ),
            results=results or ToolResultSpec(),
        ),
        handler=handler,
        permission=permission,
        resource_claims=(
            ()
            if serial_resource is None
            else (ResourceClaim("test_serial", serial_resource, "write"),)
        ),
    )


@pytest.mark.asyncio
async def test_tool_scheduler_passes_ordinary_json_containers_to_handlers() -> None:
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    received_arguments: list[dict[str, object]] = []

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_json_arguments_1"
        received_arguments.append(arguments)
        return {"summary": "accepted"}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_json_arguments_1",
                tool_name="json_arguments_tool",
                handler=_handler,
                arguments={
                    "bullets": ["one", "two"],
                    "filters": {"currencies": ["HKD", "USD"]},
                },
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    assert received_arguments == [
        {
            "bullets": ["one", "two"],
            "filters": {"currencies": ["HKD", "USD"]},
        }
    ]
    assert isinstance(received_arguments[0]["bullets"], list)
    filters = received_arguments[0]["filters"]
    assert isinstance(filters, dict)
    assert isinstance(filters["currencies"], list)


@pytest.mark.asyncio
async def test_scheduler_blocks_tool_after_nonretryable_reported_failure() -> None:
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    calls = 0

    async def _handler(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        nonlocal calls
        calls += 1
        assert call_id == "call_analysis_1"
        return {
            "error": True,
            "error_code": "analysis_manifest_invalid",
            "retryable": False,
            "summary": "The analysis result manifest is invalid.",
        }

    state = ToolRuntimeState()
    scheduler = ToolSchedulerV2(tool_runtime_state=state)
    first = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_analysis_1",
                tool_name="analysis_exec",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id="session-1",
    )
    second = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_analysis_2",
                tool_name="analysis_exec",
                handler=_handler,
                arguments={"cmd": "print('repaired')"},
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id="session-1",
    )

    assert calls == 1
    assert state.nonretryable_failure_for("analysis_exec") == (
        "analysis_manifest_invalid"
    )
    first_result = next(
        event for event in first.events if isinstance(event, SchedulerToolResult)
    )
    second_result = next(
        event for event in second.events if isinstance(event, SchedulerToolResult)
    )
    assert first_result.outcome.handler_executed is True
    assert second_result.outcome.handler_executed is False
    assert second_result.output["error_code"] == "tool_nonretryable_retry_blocked"
    assert second_result.output["retryable"] is False


@pytest.mark.asyncio
async def test_duplicate_writes_in_one_batch_observe_uncertain_outcome() -> None:
    from vestry.orchestrator.tool_outcome import ToolOutcome
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    commits = 0

    async def write(_arguments, *, call_id):
        nonlocal commits
        assert call_id == "write-0"
        commits += 1
        await asyncio.sleep(0)
        return ToolOutcome.execution_uncertain(tool_name="write_record")

    result = await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
        tuple(
            _buffered_call(
                index=index,
                call_id=f"write-{index}",
                tool_name="write_record",
                handler=write,
                execution_mode=ExecutionMode.EXTERNAL_WRITE,
            )
            for index in range(2)
        ),
        session_id="session-1",
    )
    outcomes = [
        event.outcome
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    ]
    assert commits == 1
    assert outcomes[0].kind.value == "execution_uncertain"
    assert outcomes[1].kind.value == "blocked"
    assert outcomes[1].response_action.value == "reconcile"


@pytest.mark.asyncio
async def test_scheduler_surfaces_value_error_as_domain_rejection() -> None:
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    async def _handler(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_domain_rejection"
        raise ValueError("unsupported scope")

    result = await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_domain_rejection",
                tool_name="canonical_read",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id="session-1",
    )

    event = next(
        item for item in result.events if isinstance(item, SchedulerToolResult)
    )
    assert event.outcome.error_code == "tool_domain_rejection"
    assert event.output["summary"] == (
        "canonical_read rejected the request: unsupported scope"
    )


@pytest.mark.asyncio
async def test_persisted_result_keeps_full_live_event_and_compact_model_output(
    tmp_path,
) -> None:
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    output = {"summary": "Analysis complete.", "rows": [{"value": "x" * 200}]}

    async def _handler(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_persisted"
        return output

    result = await ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState(),
        tool_result_store=FileToolResultStore(base_dir=tmp_path),
    ).execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_persisted",
                tool_name="large_read",
                handler=_handler,
                permission=PermissionDecision.allow(),
                results=ToolResultSpec(persist_above_chars=10),
            ),
        ),
        session_id="session-persisted",
    )

    event = next(
        item for item in result.events if isinstance(item, SchedulerToolResult)
    )
    assert event.event_output == output
    provider_output = json.loads(result.pending_tool_outputs[0]["output"])
    assert provider_output["kind"] == "tool_result_reference"


def test_proposal_scheduling_uses_interaction_contract_not_tool_name() -> None:
    from vestry.orchestrator.tool_scheduler import BufferedToolCall, _is_proposal_call

    async def _handler(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id.startswith("call_")
        return {}

    def _call(name: str, interaction_kind: str) -> BufferedToolCall:
        tool_def = ToolDef(
            name=name,
            input_schema={"type": "object", "properties": {}},
            handler=_handler,
            display=ToolDisplaySpec(
                user_facing_name=name,
                capability_kind="action",
                interaction_kind=interaction_kind,  # type: ignore[arg-type]
            ),
        )
        return BufferedToolCall(
            index=0,
            call_id=f"call_{name}",
            wire_tool_name=name,
            effective_tool_name=name,
            tool_ref=f"{name}@1",
            arguments={},
            tool_def=tool_def,
            handler=_handler,
            permission=PermissionDecision.allow(),
        )

    assert _is_proposal_call(_call("materialize_review", "proposal")) is True
    assert _is_proposal_call(_call("propose_fake", "none")) is False


@pytest.mark.asyncio
async def test_parallel_results_stream_in_completion_order_but_provider_outputs_stay_call_order() -> (  # noqa: E501
    None
):
    from vestry.orchestrator.tool_scheduler import (
        SchedulerToolResult,
        ToolSchedulerV2,
    )

    release_slow = asyncio.Event()
    fast_finished = asyncio.Event()
    live_results: list[str] = []

    async def _slow(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_slow"
        await release_slow.wait()
        return {"summary": "slow done"}

    async def _fast(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_fast"
        fast_finished.set()
        return {"summary": "fast done"}

    scheduler = ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState(),
        max_concurrency=2,
    )
    task = asyncio.create_task(
        scheduler.execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="call_slow",
                    tool_name="slow_tool",
                    handler=_slow,
                    permission=PermissionDecision.allow(),
                ),
                _buffered_call(
                    index=1,
                    call_id="call_fast",
                    tool_name="fast_tool",
                    handler=_fast,
                    permission=PermissionDecision.allow(),
                ),
            ),
            session_id=None,
            event_sink=lambda event: (
                live_results.append(event.call_id)
                if isinstance(event, SchedulerToolResult)
                else None
            ),
        )
    )

    await asyncio.wait_for(fast_finished.wait(), timeout=0.5)
    for _ in range(20):
        if live_results:
            break
        await asyncio.sleep(0)
    assert live_results == ["call_fast"]
    release_slow.set()
    result = await asyncio.wait_for(task, timeout=0.5)

    assert live_results == ["call_fast", "call_slow"]
    assert [
        event.call_id
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    ] == ["call_fast", "call_slow"]
    assert [output["call_id"] for output in result.pending_tool_outputs] == [
        "call_slow",
        "call_fast",
    ]


@pytest.mark.asyncio
async def test_scheduler_does_not_expose_pydantic_validation_details() -> None:
    from pydantic import BaseModel

    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    class _StructuredInput(BaseModel):
        citation_aliases: tuple[str, ...]

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_invalid_contract"
        _StructuredInput.model_validate(arguments)
        return {}

    result = await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_invalid_contract",
                tool_name="submit_attribution_plan",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    tool_result = next(
        event for event in result.events if isinstance(event, SchedulerToolResult)
    )
    assert tool_result.output == {
        "error": True,
        "kind": "tool_error",
        "error_code": "tool_internal_contract_invalid",
        "response_action": "continue_without_result",
        "tool_name": "submit_attribution_plan",
        "summary": (
            "Tool 'submit_attribution_plan' encountered an internal contract failure. "
            "Do not retry with different arguments; report this tool as "
            "temporarily unavailable."
        ),
    }
    assert "ValidationError" not in str(tool_result.output)
    assert "input_value" not in str(tool_result.output)
    assert "pydantic.dev" not in str(tool_result.output)


@pytest.mark.asyncio
async def test_tool_start_means_handler_has_acquired_an_execution_slot() -> None:
    from vestry.orchestrator.tool_scheduler import SchedulerToolStart, ToolSchedulerV2

    release_first = asyncio.Event()
    first_running = asyncio.Event()
    live_starts: list[str] = []

    async def _first(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_first_slot"
        first_running.set()
        await release_first.wait()
        return {"summary": "first done"}

    async def _second(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_second_slot"
        return {"summary": "second done"}

    scheduler = ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState(),
        max_concurrency=1,
    )
    task = asyncio.create_task(
        scheduler.execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="call_first_slot",
                    tool_name="first_slot",
                    handler=_first,
                    permission=PermissionDecision.allow(),
                ),
                _buffered_call(
                    index=1,
                    call_id="call_second_slot",
                    tool_name="second_slot",
                    handler=_second,
                    permission=PermissionDecision.allow(),
                ),
            ),
            session_id=None,
            event_sink=lambda event: (
                live_starts.append(event.call_id)
                if isinstance(event, SchedulerToolStart)
                else None
            ),
        )
    )

    await asyncio.wait_for(first_running.wait(), timeout=0.5)
    await asyncio.sleep(0)
    assert live_starts == ["call_first_slot"]

    release_first.set()
    await asyncio.wait_for(task, timeout=0.5)
    assert live_starts == ["call_first_slot", "call_second_slot"]


@pytest.mark.asyncio
async def test_scheduler_runtime_events_preserve_buffered_tool_contract_snapshot() -> (
    None
):
    from vestry.orchestrator.tool_scheduler import (
        SchedulerPermissionRequest,
        SchedulerToolResult,
        SchedulerToolStart,
        ToolSchedulerV2,
    )
    from vestry.runtime.loop.model_loop import (
        RuntimeToolEnd,
        RuntimeToolPermissionRequest,
        RuntimeToolStart,
        _runtime_event_from_scheduler,
    )

    async def _handler(
        _arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_snapshot"
        return {"summary": "done"}

    call = _buffered_call(
        index=0,
        call_id="call_snapshot",
        tool_name="snapshot_tool",
        handler=_handler,
        permission=PermissionDecision.allow(),
    )
    result = await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
        (call,), session_id=None
    )

    start = next(
        event for event in result.events if isinstance(event, SchedulerToolStart)
    )
    end = next(
        event for event in result.events if isinstance(event, SchedulerToolResult)
    )
    assert start.tool_def is call.tool_def
    assert end.tool_def is call.tool_def

    runtime_start = _runtime_event_from_scheduler(start)
    runtime_end = _runtime_event_from_scheduler(end)
    assert isinstance(runtime_start, RuntimeToolStart)
    assert isinstance(runtime_end, RuntimeToolEnd)
    assert runtime_start.tool_def is call.tool_def
    assert runtime_end.tool_def is call.tool_def

    permission_call = _buffered_call(
        index=0,
        call_id="call_permission_snapshot",
        tool_name="permission_snapshot_tool",
        handler=_handler,
        permission=PermissionDecision.ask(reason="confirm", rule_id="test"),
    )
    permission_result = await ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState()
    ).execute_turn((permission_call,), session_id=None)
    request = next(
        event
        for event in permission_result.events
        if isinstance(event, SchedulerPermissionRequest)
    )
    runtime_request = _runtime_event_from_scheduler(request)
    assert request.tool_def is permission_call.tool_def
    assert isinstance(runtime_request, RuntimeToolPermissionRequest)
    assert runtime_request.tool_def is permission_call.tool_def


@pytest.mark.asyncio
async def test_scheduler_runs_safe_batches_with_cap_and_stable_order() -> None:
    from vestry.orchestrator.tool_scheduler import (
        SchedulerToolResult,
        SchedulerToolStart,
        ToolSchedulerV2,
    )

    active = 0
    max_active = 0
    handler_call_ids: set[str] = set()

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        nonlocal active, max_active
        del arguments
        assert call_id in {"call_1", "call_2", "call_3"}
        handler_call_ids.add(call_id)
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.02)
        active -= 1
        return {"summary": "ok"}

    scheduler = ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState(),
        max_concurrency=2,
    )
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_1",
                tool_name="safe_1",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
            _buffered_call(
                index=1,
                call_id="call_2",
                tool_name="safe_2",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
            _buffered_call(
                index=2,
                call_id="call_3",
                tool_name="safe_3",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    assert max_active == 2
    assert handler_call_ids == {"call_1", "call_2", "call_3"}
    assert [
        event.call_id
        for event in result.events
        if isinstance(event, SchedulerToolStart)
    ] == ["call_1", "call_2", "call_3"]
    assert [
        event.call_id
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    ] == ["call_1", "call_2", "call_3"]
    event_positions = {
        (type(event).__name__, event.call_id): index
        for index, event in enumerate(result.events)
    }
    assert event_positions[("SchedulerToolStart", "call_3")] > min(
        event_positions[("SchedulerToolResult", "call_1")],
        event_positions[("SchedulerToolResult", "call_2")],
    )
    for call_id in ("call_1", "call_2", "call_3"):
        assert (
            event_positions[("SchedulerToolStart", call_id)]
            < event_positions[("SchedulerToolResult", call_id)]
        )
    grouped_events = [
        event
        for event in result.events
        if isinstance(event, SchedulerToolStart | SchedulerToolResult)
    ]
    assert all(event.execution_group is not None for event in grouped_events)
    assert {
        event.execution_group.id  # type: ignore[union-attr]
        for event in grouped_events
    } == {"tool-group:call_1"}
    assert {
        event.execution_group.mode  # type: ignore[union-attr]
        for event in grouped_events
    } == {"parallel"}
    assert {
        (
            event.call_id,
            event.execution_group.index,  # type: ignore[union-attr]
            event.execution_group.size,  # type: ignore[union-attr]
        )
        for event in grouped_events
    } == {
        ("call_1", 0, 3),
        ("call_2", 1, 3),
        ("call_3", 2, 3),
    }


@pytest.mark.asyncio
async def test_parallel_display_group_includes_skill_members() -> None:
    from vestry.orchestrator.tool_scheduler import (
        SchedulerToolResult,
        SchedulerToolStart,
        ToolSchedulerV2,
    )

    handler_call_ids: set[str] = set()

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id in {"call_visible_1", "call_skill"}
        handler_call_ids.add(call_id)
        return {"summary": "ok", **arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_visible_1",
                tool_name="quant_get_expenses",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
            _buffered_call(
                index=1,
                call_id="call_skill",
                tool_name="Skill",
                handler=_handler,
                arguments={"skill": "budget-reallocation"},
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    lifecycle_events = [
        event
        for event in result.events
        if isinstance(event, SchedulerToolStart | SchedulerToolResult)
    ]
    assert handler_call_ids == {"call_visible_1", "call_skill"}
    assert len(lifecycle_events) == 4
    assert all(event.execution_group.size == 2 for event in lifecycle_events)


@pytest.mark.asyncio
async def test_parallel_display_group_preserves_indices_for_skill_members() -> (
    None
):
    from vestry.orchestrator.tool_scheduler import (
        SchedulerToolResult,
        SchedulerToolStart,
        ToolSchedulerV2,
    )

    handler_call_ids: set[str] = set()

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id in {
            "call_skill",
            "call_visible_1",
            "call_visible_2",
        }
        handler_call_ids.add(call_id)
        return {"summary": "ok", **arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        tuple(
            _buffered_call(
                index=index,
                call_id=call_id,
                tool_name=tool_name,
                handler=_handler,
                arguments=arguments,
                permission=PermissionDecision.allow(),
            )
            for index, (call_id, tool_name, arguments) in enumerate(
                (
                    ("call_skill", "Skill", {"skill": "budget-reallocation"}),
                    ("call_visible_1", "quant_get_expenses", {}),
                    ("call_visible_2", "ledger_transactions_query", {}),
                )
            )
        ),
        session_id=None,
    )

    lifecycle_events = [
        event
        for event in result.events
        if isinstance(event, SchedulerToolStart | SchedulerToolResult)
    ]
    assert handler_call_ids == {
        "call_skill",
        "call_visible_1",
        "call_visible_2",
    }
    groups_by_call = {
        event.call_id: event.execution_group
        for event in lifecycle_events
        if isinstance(event, SchedulerToolStart)
    }
    assert groups_by_call["call_skill"].index == 0
    assert groups_by_call["call_visible_1"] is not None
    assert groups_by_call["call_visible_2"] is not None
    assert groups_by_call["call_visible_1"].id == "tool-group:call_skill"
    assert groups_by_call["call_visible_2"].id == "tool-group:call_skill"
    assert (
        groups_by_call["call_visible_1"].index,
        groups_by_call["call_visible_1"].size,
    ) == (1, 3)
    assert (
        groups_by_call["call_visible_2"].index,
        groups_by_call["call_visible_2"].size,
    ) == (2, 3)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("execution_mode", "permission_class", "side_effect", "action", "retryable"),
    (
        (ExecutionMode.READ, "read", "none", "retry_runtime", True),
        (
            ExecutionMode.WORKSPACE_WRITE,
            "read",
            "uncertain",
            "reconcile",
            False,
        ),
        (
            ExecutionMode.EXTERNAL_WRITE,
            "write",
            "uncertain",
            "reconcile",
            False,
        ),
    ),
)
async def test_tool_scheduler_enforces_deadlines_with_structured_timeout_output(
    execution_mode: ExecutionMode,
    permission_class: str,
    side_effect: str,
    action: str,
    retryable: bool,
) -> None:
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    async def _slow_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "call_timeout_1"
        await asyncio.sleep(0.05)
        return {"summary": "slow"}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_timeout_1",
                tool_name="slow_tool",
                handler=_slow_handler,
                permission=PermissionDecision.allow(),
                deadline_seconds=0.01,
                execution_mode=execution_mode,
                permission_class=permission_class,
            ),
        ),
        session_id=None,
    )

    tool_result = next(
        event for event in result.events if isinstance(event, SchedulerToolResult)
    )
    assert tool_result.output["error"] is True
    assert tool_result.output["error_code"] == "tool_timeout"
    assert tool_result.output["retryable"] is retryable
    assert tool_result.outcome.audit_record() == {
        "schema_version": 2,
        "kind": "timed_out",
        "execution_state": "started",
        "side_effect_state": side_effect,
        "response_action": action,
        "error_code": "tool_timeout",
    }


@pytest.mark.asyncio
async def test_scheduler_cancels_cancelable_tools_before_permission_pause() -> None:
    from vestry.orchestrator.tool_scheduler import (
        SchedulerToolResult,
        ToolSchedulerV2,
    )

    cancelled = asyncio.Event()

    async def _cancelable_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "call_cancel_1"
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def _permission_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_ask_1"
        return {"arguments": arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_cancel_1",
                tool_name="cancelable_tool",
                handler=_cancelable_handler,
                permission=PermissionDecision.allow(),
                interrupt_behavior="cancel",
            ),
            _buffered_call(
                index=1,
                call_id="call_ask_1",
                tool_name="approval_tool",
                handler=_permission_handler,
                permission=PermissionDecision.ask(reason="Approval required."),
            ),
        ),
        session_id=None,
    )

    tool_result = next(
        event
        for event in result.events
        if isinstance(event, SchedulerToolResult) and event.call_id == "call_cancel_1"
    )
    assert cancelled.is_set() is True
    assert tool_result.output["error"] is True
    assert tool_result.output["error_code"] == "tool_cancelled"
    assert result.pending_permission_requests == (
        {
            "call_id": "call_ask_1",
            "tool_name": "approval_tool",
            "wire_tool_name": "approval_tool",
            "tool_ref": "approval_tool@1",
            "arguments": {},
            "reason": "Approval required.",
            "matched_rule": None,
        },
    )


@pytest.mark.asyncio
async def test_permission_request_can_add_trusted_confirmation_fields() -> None:
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_ask_1"
        return arguments

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_ask_1",
                tool_name="approval_tool",
                handler=_handler,
                arguments={"action": "create"},
                permission=PermissionDecision.ask(reason="Approval required."),
                prepare_permission_matcher=lambda arguments: {
                    **arguments,
                    "trusted_scope": "current user",
                },
            ),
        ),
        session_id=None,
    )

    assert result.pending_permission_requests[0]["arguments"] == {
        "action": "create",
        "trusted_scope": "current user",
    }


@pytest.mark.asyncio
async def test_permission_matcher_contract_failure_is_fatal() -> None:
    from vestry.orchestrator.tool_outcome import ToolRuntimeFatalError
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        return {"arguments": arguments, "call_id": call_id}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    with pytest.raises(ToolRuntimeFatalError, match="permission matcher"):
        await scheduler.execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="call-invalid-matcher",
                    tool_name="approval_tool",
                    handler=_handler,
                    permission=PermissionDecision.ask(reason="Approval required."),
                    prepare_permission_matcher=lambda _arguments: [],
                ),
            ),
            session_id=None,
        )


@pytest.mark.asyncio
async def test_scheduler_allows_blocking_tools_before_permission_pause() -> None:
    from vestry.orchestrator.tool_scheduler import (
        SchedulerToolResult,
        ToolSchedulerV2,
    )

    finished = asyncio.Event()

    async def _blocking_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "call_block_1"
        await asyncio.sleep(0.01)
        finished.set()
        return {"summary": "completed"}

    async def _permission_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_ask_1"
        return {"arguments": arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_block_1",
                tool_name="blocking_tool",
                handler=_blocking_handler,
                permission=PermissionDecision.allow(),
                interrupt_behavior="block",
            ),
            _buffered_call(
                index=1,
                call_id="call_ask_1",
                tool_name="approval_tool",
                handler=_permission_handler,
                permission=PermissionDecision.ask(reason="Approval required."),
            ),
        ),
        session_id=None,
    )

    tool_result = next(
        event
        for event in result.events
        if isinstance(event, SchedulerToolResult) and event.call_id == "call_block_1"
    )
    assert finished.is_set() is True
    assert tool_result.output == {"summary": "completed"}
    assert result.pending_permission_requests == (
        {
            "call_id": "call_ask_1",
            "tool_name": "approval_tool",
            "wire_tool_name": "approval_tool",
            "tool_ref": "approval_tool@1",
            "arguments": {},
            "reason": "Approval required.",
            "matched_rule": None,
        },
    )


@pytest.mark.asyncio
async def test_scheduler_suspends_remaining_calls_after_first_permission_request() -> (
    None
):
    from vestry.orchestrator.tool_scheduler import (
        SchedulerPermissionRequest,
        SchedulerToolResult,
        ToolSchedulerV2,
    )

    executed: list[str] = []
    executed_call_ids: list[str] = []

    async def _ready_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        label = str(arguments["label"])
        assert (
            call_id
            == {
                "before": "call_ready_1",
                "after": "call_ready_2",
            }[label]
        )
        executed.append(label)
        executed_call_ids.append(call_id)
        return {"summary": f"ran {label}"}

    async def _permission_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_ask_1"
        return {"arguments": arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_ready_1",
                tool_name="ready_before_ask",
                handler=_ready_handler,
                arguments={"label": "before"},
                permission=PermissionDecision.allow(),
            ),
            _buffered_call(
                index=1,
                call_id="call_ask_1",
                tool_name="approval_tool",
                handler=_permission_handler,
                permission=PermissionDecision.ask(reason="Approval required."),
            ),
            _buffered_call(
                index=2,
                call_id="call_ready_2",
                tool_name="ready_after_ask",
                handler=_ready_handler,
                arguments={"label": "after"},
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    tool_results = [
        event.call_id
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    ]
    assert executed == ["before"]
    assert executed_call_ids == ["call_ready_1"]
    assert tool_results == ["call_ready_1"]
    assert any(
        isinstance(event, SchedulerPermissionRequest) and event.call_id == "call_ask_1"
        for event in result.events
    )
    assert all(
        pending_output["call_id"] != "call_ready_2"
        for pending_output in result.pending_tool_outputs
    )
    assert [call.call_id for call in result.deferred_calls] == ["call_ready_2"]


@pytest.mark.asyncio
async def test_tool_scheduler_emits_passthrough_resolution_before_running_tool() -> (
    None
):
    from vestry.orchestrator.tool_scheduler import (
        SchedulerPermissionResolved,
        SchedulerToolStart,
        ToolSchedulerV2,
    )

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_passthrough_1"
        return {"summary": "ok", "arguments": arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_passthrough_1",
                tool_name="passthrough_tool",
                handler=_handler,
                permission=PermissionDecision.passthrough(reason="Rule matched."),
            ),
        ),
        session_id=None,
    )

    assert isinstance(result.events[0], SchedulerPermissionResolved)
    assert result.events[0].decision == "passthrough"
    assert isinstance(result.events[1], SchedulerToolStart)


@pytest.mark.asyncio
async def test_tool_scheduler_uses_shared_permission_output_for_denials() -> None:
    from vestry.orchestrator.tool_outcome import ToolOutcomeKind, ToolSideEffectState
    from vestry.orchestrator.tool_scheduler import (
        SchedulerPermissionResolved,
        SchedulerToolResult,
        ToolSchedulerV2,
    )

    handler_called = False

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        nonlocal handler_called
        assert call_id == "call_deny_1"
        handler_called = True
        return {"arguments": arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_deny_1",
                tool_name="approval_tool",
                handler=_handler,
                permission=PermissionDecision.deny(
                    reason="User denied.",
                    rule_id="user-decision",
                ),
            ),
        ),
        session_id=None,
    )

    assert handler_called is False
    permission_event, result_event = result.events
    assert permission_event == SchedulerPermissionResolved(
        call_id="call_deny_1",
        tool_name="approval_tool",
        decision="deny",
        reason="User denied.",
        matched_rule="user-decision",
    )
    assert isinstance(result_event, SchedulerToolResult)
    assert result_event.outcome.kind is ToolOutcomeKind.BLOCKED
    assert result_event.outcome.handler_executed is False
    assert result_event.outcome.side_effect_state is ToolSideEffectState.NONE
    assert result_event.output["decision"] == "deny"
    assert result.pending_tool_outputs == (
        {
            "type": "function_call_output",
            "call_id": "call_deny_1",
            "output": json.dumps(
                {
                    "kind": "tool_permission",
                    "tool_name": "approval_tool",
                    "decision": "deny",
                    "status": "resolved",
                    "reason": "User denied.",
                    "matched_rule": "user-decision",
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
    )


@pytest.mark.asyncio
async def test_scheduler_keeps_fast_cancelable_result_after_late_interrupt() -> None:
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    async def _fast_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_fast_1"
        return {"summary": "finished fast", "arguments": arguments}

    async def _permission_handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        assert call_id == "call_ask_1"
        return {"arguments": arguments}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_fast_1",
                tool_name="fast_cancelable_tool",
                handler=_fast_handler,
                permission=PermissionDecision.allow(),
                interrupt_behavior="cancel",
            ),
            _buffered_call(
                index=1,
                call_id="call_ask_1",
                tool_name="approval_tool",
                handler=_permission_handler,
                permission=PermissionDecision.ask(reason="Approval required."),
            ),
        ),
        session_id=None,
    )

    tool_result = next(
        event
        for event in result.events
        if isinstance(event, SchedulerToolResult) and event.call_id == "call_fast_1"
    )
    assert tool_result.output == {
        "summary": "finished fast",
        "arguments": {},
    }


@pytest.mark.asyncio
async def test_tool_scheduler_emits_serial_start_and_result_in_execution_order() -> (
    None
):
    from vestry.orchestrator.tool_scheduler import (
        SchedulerToolResult,
        SchedulerToolStart,
        ToolSchedulerV2,
    )

    execution_order: list[str] = []
    executed_call_ids: list[str] = []

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        label = str(arguments["label"])
        assert (
            call_id
            == {
                "one": "call_serial_1",
                "two": "call_serial_2",
            }[label]
        )
        execution_order.append(f"run:{label}")
        executed_call_ids.append(call_id)
        await asyncio.sleep(0.01)
        return {"summary": f"ran {label}"}

    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="call_serial_1",
                tool_name="serial_1",
                handler=_handler,
                arguments={"label": "one"},
                permission=PermissionDecision.allow(),
                serial_resource="shared",
            ),
            _buffered_call(
                index=1,
                call_id="call_serial_2",
                tool_name="serial_2",
                handler=_handler,
                arguments={"label": "two"},
                permission=PermissionDecision.allow(),
                serial_resource="shared",
            ),
        ),
        session_id=None,
    )

    assert execution_order == ["run:one", "run:two"]
    assert executed_call_ids == ["call_serial_1", "call_serial_2"]
    assert [type(event).__name__ for event in result.events] == [
        "SchedulerToolStart",
        "SchedulerToolResult",
        "SchedulerToolStart",
        "SchedulerToolResult",
    ]
    assert isinstance(result.events[0], SchedulerToolStart)
    assert result.events[0].call_id == "call_serial_1"
    assert isinstance(result.events[1], SchedulerToolResult)
    assert result.events[1].call_id == "call_serial_1"
    assert isinstance(result.events[2], SchedulerToolStart)
    assert result.events[2].call_id == "call_serial_2"


@pytest.mark.asyncio
async def test_result_payload_decodes_once_and_event_mutation_cannot_change_model(
    monkeypatch,
):
    from vestry.orchestrator.tool_outcome import ToolOutcome
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    decodes = 0
    original = ToolOutcome.public_payload

    def counted(self):
        nonlocal decodes
        decodes += 1
        return original(self)

    monkeypatch.setattr(ToolOutcome, "public_payload", counted)

    async def handler(_arguments, *, call_id):
        assert call_id == "one"
        return {"rows": [{"amount": 42}], "summary": "read"}

    def mutate_event(event):
        if isinstance(event, SchedulerToolResult):
            event.event_output["rows"][0]["amount"] = 999

    result = await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
        (_buffered_call(index=0, call_id="one", tool_name="read", handler=handler),),
        session_id="s",
        event_sink=mutate_event,
    )
    assert decodes == 1
    assert (
        json.loads(result.pending_tool_outputs[0]["output"])["rows"][0]["amount"] == 42
    )
