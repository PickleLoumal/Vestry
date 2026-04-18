"""Tests for SkillHookEngine and tool_scheduler whitelist enforcement."""

from __future__ import annotations

import pytest

from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.skills.constants import SKILL_TOOL_NAME
from vestry.runtime.skills.hooks import SkillHookEngine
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
    assert decision.allow is True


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
    assert decision.allow is True


def test_pre_tool_call_blocks_outside_whitelist() -> None:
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

    allowed = engine.pre_tool_call("quant_get_balance", {}, state=state)
    assert allowed.allow is True

    blocked = engine.pre_tool_call("cashflow_project_runway", {}, state=state)
    assert blocked.allow is False
    assert blocked.error_output is not None
    assert blocked.error_output.get("error_code") == "skill_tool_not_allowed"


def test_pre_tool_call_always_allows_protocol_tools() -> None:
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

    for protocol_tool in (SKILL_TOOL_NAME, "ask_user_question", "tool_result_fetch"):
        assert engine.pre_tool_call(protocol_tool, {}, state=state).allow is True


def test_pre_tool_call_unions_multiple_active_whitelists() -> None:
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

    assert engine.pre_tool_call("alpha", {}, state=state).allow is True
    assert engine.pre_tool_call("beta", {}, state=state).allow is True
    assert engine.pre_tool_call("gamma", {}, state=state).allow is False


def _buffered_call(
    *,
    index: int,
    call_id: str,
    tool_name: str,
    handler,
    arguments: dict[str, object] | None = None,
    permission: PermissionDecision | None = None,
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
            is_concurrent_safe=(lambda _request: True),
            interrupt_behavior="block",
            deadline_seconds=None,
        ),
    )
    return BufferedToolCall(
        index=index,
        call_id=call_id,
        tool_name=tool_name,
        arguments={} if arguments is None else arguments,
        tool_def=tool_def,
        handler=handler,
        permission=permission,
    )


@pytest.mark.asyncio
async def test_scheduler_blocks_call_outside_whitelist() -> None:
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

    async def _handler(arguments: dict[str, object]) -> dict[str, object]:
        del arguments
        invocations.append("ran")
        return {"summary": "should not be reached"}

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

    assert invocations == [], "blocked tool should never run"
    assert len(result.pending_tool_outputs) == 1
    body = result.pending_tool_outputs[0]["output"]
    assert "skill_tool_not_allowed" in body


@pytest.mark.asyncio
async def test_scheduler_allows_whitelisted_tool() -> None:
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

    async def _handler(arguments: dict[str, object]) -> dict[str, object]:
        del arguments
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

    async def _handler(arguments: dict[str, object]) -> dict[str, object]:
        del arguments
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
