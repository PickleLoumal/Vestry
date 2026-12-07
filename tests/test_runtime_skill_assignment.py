"""Discovery and loading share the turn assignment, independent of UI location."""

import pytest

from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.skills.catalog_formatter import format_skill_catalog_markdown
from vestry.runtime.skills.context import skill_invocation_scope
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.skills.skill_tool import skill_tool_handler
from vestry.runtime.skills.visibility import visible_skill_manifests


@pytest.mark.asyncio
async def test_restored_turn_can_read_loaded_companion_without_reloading_entry():
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="actor-1"):
            loaded = await skill_tool_handler({"skill": "pf-savings-goals"})
            assert not loaded.get("error")
    finally:
        reset_active_tool_runtime_state(token)

    restored = ToolRuntimeState.from_dict(state.to_dict())
    token = set_active_tool_runtime_state(restored)
    try:
        with skill_invocation_scope(actor="actor-1"):
            companion = await skill_tool_handler(
                {"skill": "pf-savings-goals", "resource": "funding-plan.md"}
            )
            assert not companion.get("error")
            assert "Goal funding" in companion["protocol_markdown"]
            again = await skill_tool_handler({"skill": "pf-savings-goals"})
            assert again["already_active"]
    finally:
        reset_active_tool_runtime_state(token)
    next_turn = ToolRuntimeState.from_dict(restored.to_session_dict())
    assert not next_turn.active_skills
    token = set_active_tool_runtime_state(next_turn)
    try:
        with skill_invocation_scope(actor="actor-1"):
            fresh = await skill_tool_handler(
                {"skill": "pf-savings-goals", "resource": "funding-plan.md"}
            )
            assert fresh["entry_protocol_markdown"]
            assert fresh["protocol_markdown"] == companion["protocol_markdown"]
            assert next_turn.active_skills == ["pf-savings-goals"]
    finally:
        reset_active_tool_runtime_state(token)



@pytest.mark.parametrize(
    "route", [None, "/chat", "/overview", "/budgets/123", "/onboarding"]
)
@pytest.mark.parametrize("ledger", [None, "ledger-a"])
@pytest.mark.parametrize("role", [None, "owner", "viewer"])
@pytest.mark.parametrize("automation", [False, True])
def test_restored_turn_catalog_depends_only_on_explicit_assignment(
    route, ledger, role, automation
):
    metadata = {"actor_role": role}
    if automation:
        metadata.update(
            automation_id="a-1", automation_skill_ids=["subscription-editor"]
        )
    context = TurnContextSnapshot.from_chat_stream(
        run_id="skill-assignment",
        query="Review subscriptions",
        session_id="s-1",
        provider="gemini",
        provider_model="test",
        actor="actor-1",
        current_route=route,
        active_ledger_id=ledger,
        extra_metadata=metadata,
    )
    restored = TurnContextSnapshot.from_turn_request(context.to_turn_request())
    registry = SkillRegistry.default()
    allowed = restored.allowed_skill_ids_for_turn()
    expected = (
        set()
        if route == "/onboarding"
        else {"subscription-editor"}
        if automation
        else {m.id for m in registry.manifests_in_listing_order()}
    )
    assert {
        m.id for m in visible_skill_manifests(registry, allowed_skill_ids=allowed)
    } == expected
    catalog = format_skill_catalog_markdown(registry, allowed_skill_ids=allowed)
    listed = {
        m.id for m in registry.manifests_in_listing_order() if f"`{m.id}`" in catalog
    }
    if allowed is None:
        assert listed < expected
        assert 'action="search"' in catalog
    else:
        assert listed == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"skill": "subscription-editor"},
        {"skill": "subscriptions"},
        {"skill": "subscription-editor", "args": "reload"},
        {"skill": "subscription-editor", "resource": "workflow.md"},
    ],
)
async def test_assignment_precedes_already_loaded_reload_alias_and_companion(arguments):
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="actor-1"):
            loaded = await skill_tool_handler({"skill": "subscription-editor"})
            assert not loaded.get("error")
            assert "subscription-editor" in state.active_skills
            with skill_invocation_scope(
                actor="actor-1", allowed_skill_ids=("dream-profile",)
            ):
                denied = await skill_tool_handler(arguments)
                assert denied.get("error") is True
                assert "not available in this context" in denied["summary"]
                assert "protocol_markdown" not in denied
            again = await skill_tool_handler({"skill": "subscriptions"})
            assert again.get("already_active") is True
    finally:
        reset_active_tool_runtime_state(token)


@pytest.mark.asyncio
async def test_assigned_skill_can_read_companion_without_inlining_it():
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(
            actor="actor-1", allowed_skill_ids=("pf-savings-goals",)
        ):
            args = {"skill": "pf-savings-goals", "resource": "funding-plan.md"}
            first = await skill_tool_handler(args)
            assert "# Goal funding from the personal ledger" in first["protocol_markdown"]
            assert "# Goal funding from the personal ledger" not in first["entry_protocol_markdown"]
            again = await skill_tool_handler(args)
            assert again["protocol_markdown"] == first["protocol_markdown"]
            assert "entry_protocol_markdown" not in again
            traversal = await skill_tool_handler(
                {"skill": "pf-savings-goals", "resource": "../SKILL.md"}
            )
            assert traversal.get("error") is True
    finally:
        reset_active_tool_runtime_state(token)
