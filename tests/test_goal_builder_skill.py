from __future__ import annotations

from pathlib import Path

import pytest

from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.skills.context import skill_invocation_scope
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.skills.skill_tool import skill_tool_handler


def test_goal_builder_manifest_maps_only_to_real_registry_tools() -> None:
    from tests.test_tools_registry_golden import _build_registry

    skills = SkillRegistry.default()
    manifest = skills.get("goal-builder")
    assert manifest is not None
    analytical_skill = skills.get("pf-savings-goals")
    assert analytical_skill is not None
    assert manifest.priority > analytical_skill.priority

    tool_names = {tool.name for tool in _build_registry().tool_defs}
    assert set(manifest.allowed_tools) <= tool_names
    assert {
        "Skill",
        "analysis_exec",
        "ask_user_question",
        "market_fx_rates",
        "vql_propose",
    } <= set(manifest.allowed_tools)

    files = set(skills.list_source_files("goal-builder"))
    assert files == {
        "SKILL.md",
        "workflow.md",
    }


@pytest.mark.asyncio
async def test_goal_builder_protocol_loads_without_inlining_companions() -> None:
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="test-actor"):
            result = await skill_tool_handler({"skill": "goal-builder", "args": ""})
    finally:
        reset_active_tool_runtime_state(token)

    assert result.get("error") is not True
    assert result["summary"] == "Learning goal builder skill"
    assert result["available_resources"] == ("workflow.md",)
    protocol = result["protocol_markdown"]
    assert protocol.startswith("Base directory for this skill:")
    assert "goal.default" in protocol
    assert "Goal definition is immutable" in protocol
    assert "pf-savings-goals" in protocol
    assert "funding_binding" in protocol
    assert "workflow.md" in protocol
    assert "Do not combine these into one generic change proposal" not in protocol
    assert "Virtual bindings start at zero" not in protocol

    skill_root = Path(result["skill_root"])
    assert (skill_root / "workflow.md").is_file()
    workflow = (skill_root / "workflow.md").read_text(encoding="utf-8")
    assert "Read authoritative state" in workflow
    assert "active binding" in workflow
    assert "source provenance" in workflow
    assert "goal.archive" in workflow
    assert state.invoked_skills[0]["skill_id"] == "goal-builder"


@pytest.mark.asyncio
async def test_goal_builder_companions_load_through_skill_tool() -> None:
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="test-actor"):
            await skill_tool_handler({"skill": "goal-builder"})
            result = await skill_tool_handler(
                {"skill": "goal-builder", "resource": "workflow.md"}
            )
            traversal = await skill_tool_handler(
                {"skill": "goal-builder", "resource": "../fact-citation/SKILL.md"}
            )
    finally:
        reset_active_tool_runtime_state(token)

    assert result.get("error") is not True
    assert result["resource"] == "workflow.md"
    assert "Skill companion resource: workflow.md" in result["protocol_markdown"]
    assert "Read authoritative state" in result["protocol_markdown"]
    assert traversal.get("error") is True
    assert "Unknown or unreadable companion resource" in traversal["summary"]
