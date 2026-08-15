"""Tests for SkillHookEngine and tool_scheduler skill advisory behavior."""

from __future__ import annotations

import pytest

from vestry.orchestrator.tool_contract import (
    ToolCatalogSpec,
    ToolDef,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.skills.hooks import (
    PostToolDecision,
    PreToolDecision,
    SkillHookEngine,
)
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry


def _registry_with(*manifests: SkillManifest) -> SkillRegistry:
    return SkillRegistry({m.id: m for m in manifests})


def _engine_with(*manifests: SkillManifest) -> SkillHookEngine:
    return SkillHookEngine(registry=_registry_with(*manifests))


def test_on_load_marks_skill_active_in_state() -> None:
    skill = SkillManifest(
        id="travel-budget",
        display_name="Travel",
        description="d",
        when_to_use="w",
        allowed_tools=("quant_get_balance",),
    )
    engine = _engine_with(skill)
    state = ToolRuntimeState()

    engine.on_load(skill, state=state)

    assert state.active_skills == ["travel-budget"]


def test_pre_tool_call_no_active_skill_allows_anything() -> None:
    engine = SkillHookEngine(registry=SkillRegistry({}))
    decision = engine.pre_tool_call("quant_get_balance", {}, state=ToolRuntimeState())
    assert decision.action == "proceed"


def test_pre_tool_call_active_skill_without_allowed_tools_does_not_restrict() -> None:
    skill = SkillManifest(
        id="open",
        display_name="Open",
        description="d",
        when_to_use="w",
    )
    engine = _engine_with(skill)
    state = ToolRuntimeState()
    engine.on_load(skill, state=state)

    decision = engine.pre_tool_call("any_tool", {}, state=state)
    assert decision.action == "proceed"


def test_pre_tool_call_allowed_tools_metadata_does_not_restrict() -> None:
    skill = SkillManifest(
        id="travel-budget",
        display_name="Travel",
        description="d",
        when_to_use="w",
        allowed_tools=("quant_get_balance", "market_fx_rates"),
    )
    engine = _engine_with(skill)
    state = ToolRuntimeState()
    engine.on_load(skill, state=state)

    listed = engine.pre_tool_call("quant_get_balance", {}, state=state)
    assert listed.action == "proceed"

    unlisted = engine.pre_tool_call("cashflow_project_runway", {}, state=state)
    assert unlisted.action == "proceed"


def test_pre_tool_call_allows_protocol_tools() -> None:
    skill = SkillManifest(
        id="locked",
        display_name="Locked",
        description="d",
        when_to_use="w",
        allowed_tools=("only_this",),
    )
    engine = _engine_with(skill)
    state = ToolRuntimeState()
    engine.on_load(skill, state=state)

    for protocol_tool in ("Skill", "ask_user_question", "tool_result_fetch"):
        assert engine.pre_tool_call(protocol_tool, {}, state=state).action == "proceed"


def test_pre_tool_call_multiple_active_skills_do_not_restrict() -> None:
    a = SkillManifest(
        id="a",
        display_name="A",
        description="d",
        when_to_use="w",
        allowed_tools=("alpha",),
    )
    b = SkillManifest(
        id="b",
        display_name="B",
        description="d",
        when_to_use="w",
        allowed_tools=("beta",),
    )
    engine = _engine_with(a, b)
    state = ToolRuntimeState()
    engine.on_load(a, state=state)
    engine.on_load(b, state=state)

    assert engine.pre_tool_call("alpha", {}, state=state).action == "proceed"
    assert engine.pre_tool_call("beta", {}, state=state).action == "proceed"
    assert engine.pre_tool_call("gamma", {}, state=state).action == "proceed"


def _buffered_call(
    *,
    index: int,
    call_id: str,
    tool_name: str,
    handler,
    arguments: dict[str, object] | None = None,
    permission: PermissionDecision | None = None,
    permission_class: str = "read",
):
    from vestry.orchestrator.tool_scheduler import BufferedToolCall

    tool_def = ToolDef(
        name=tool_name,
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder=f"Run {tool_name}.",
        semantics=ToolSemanticsSpec(
            interrupt_behavior="block",
            deadline_seconds=None,
        ),
        catalog=ToolCatalogSpec(permission_class=permission_class),  # type: ignore[arg-type]
    )
    return BufferedToolCall(
        index=index,
        call_id=call_id,
        wire_tool_name=tool_name,
        effective_tool_name=tool_name,
        tool_ref=f"{tool_name}@1",
        arguments={} if arguments is None else arguments,
        tool_def=tool_def,
        handler=handler,
        permission=permission,
    )


@pytest.mark.asyncio
async def test_scheduler_allows_call_outside_allowed_tools_metadata() -> None:
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    skill = SkillManifest(
        id="travel-budget",
        display_name="Travel",
        description="d",
        when_to_use="w",
        allowed_tools=("quant_get_balance",),
    )
    engine = _engine_with(skill)
    state = ToolRuntimeState()
    engine.on_load(skill, state=state)

    invocations: list[str] = []

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "c1"
        invocations.append("ran")
        return {"summary": "ran despite unlisted tool"}

    scheduler = ToolSchedulerV2(
        tool_runtime_state=state,
        skill_hook_engine=engine,
    )
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="c1",
                tool_name="cashflow_project_runway",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    assert invocations == ["ran"]
    assert len(result.pending_tool_outputs) == 1
    body = result.pending_tool_outputs[0]["output"]
    assert "skill_tool_not_allowed" not in body


@pytest.mark.asyncio
async def test_scheduler_allows_tool_listed_in_allowed_tools_metadata() -> None:
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    skill = SkillManifest(
        id="travel-budget",
        display_name="Travel",
        description="d",
        when_to_use="w",
        allowed_tools=("quant_get_balance",),
    )
    engine = _engine_with(skill)
    state = ToolRuntimeState()
    engine.on_load(skill, state=state)

    invocations: list[str] = []

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "c1"
        invocations.append("ran")
        return {"summary": "ok"}

    scheduler = ToolSchedulerV2(
        tool_runtime_state=state,
        skill_hook_engine=engine,
    )
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="c1",
                tool_name="quant_get_balance",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    assert invocations == ["ran"]
    body = result.pending_tool_outputs[0]["output"]
    assert "skill_tool_not_allowed" not in body


@pytest.mark.asyncio
async def test_scheduler_no_active_skill_does_not_restrict() -> None:
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    state = ToolRuntimeState()  # no active skills
    engine = SkillHookEngine(registry=SkillRegistry({}))

    async def _handler(
        arguments: dict[str, object], *, call_id: str
    ) -> dict[str, object]:
        del arguments
        assert call_id == "c1"
        return {"summary": "ok"}

    scheduler = ToolSchedulerV2(
        tool_runtime_state=state,
        skill_hook_engine=engine,
    )
    result = await scheduler.execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="c1",
                tool_name="any_tool",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    body = result.pending_tool_outputs[0]["output"]
    assert "skill_tool_not_allowed" not in body


@pytest.mark.asyncio
async def test_typed_internal_pre_hook_blocks_before_handler_execution() -> None:
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    class _BlockHook:
        def pre_tool_call(self, context):
            return PreToolDecision.block(
                context.arguments,
                reason="Blocked by an internal policy.",
                error_code="internal_policy_blocked",
            )

        def post_tool_call(self, context):
            del context
            return None

    calls = 0

    async def _handler(arguments, *, call_id):
        nonlocal calls
        del arguments, call_id
        calls += 1
        return {"summary": "should not run"}

    result = await ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState(),
        skill_hook_engine=SkillHookEngine(
            registry=SkillRegistry({}),
            internal_hooks=(_BlockHook(),),
        ),
    ).execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="blocked-call",
                tool_name="blocked_tool",
                handler=_handler,
                permission=PermissionDecision.allow(),
            ),
        ),
        session_id=None,
    )

    event = next(
        item for item in result.events if isinstance(item, SchedulerToolResult)
    )
    assert calls == 0
    assert event.outcome.handler_executed is False
    assert event.output["error_code"] == "internal_policy_blocked"


@pytest.mark.asyncio
async def test_typed_post_hook_suppresses_publication_without_erasing_execution() -> (
    None
):
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    class _SuppressHook:
        def pre_tool_call(self, context):
            return PreToolDecision.proceed(context.arguments)

        def post_tool_call(self, context):
            del context
            return PostToolDecision.suppress(
                reason="Publication withheld after execution.",
                error_code="internal_publication_policy",
            )

    async def _handler(arguments, *, call_id):
        del arguments, call_id
        return {"summary": "write completed", "evidence": [{"id": "ev-1"}]}

    result = await ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState(),
        skill_hook_engine=SkillHookEngine(
            registry=SkillRegistry({}),
            internal_hooks=(_SuppressHook(),),
        ),
    ).execute_turn(
        (
            _buffered_call(
                index=0,
                call_id="suppressed-call",
                tool_name="write_tool",
                handler=_handler,
                permission=PermissionDecision.allow(),
                permission_class="write",
            ),
        ),
        session_id=None,
    )

    event = next(
        item for item in result.events if isinstance(item, SchedulerToolResult)
    )
    assert event.outcome.handler_executed is True
    assert event.outcome.side_effect_state.value == "possible"
    assert event.outcome.evidence() == [{"id": "ev-1"}]
    assert event.output["error_code"] == "internal_publication_policy"
