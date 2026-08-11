from __future__ import annotations

import json
from pathlib import Path

import pytest

from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.loop.models import TurnRequest, TurnRoute
from vestry.runtime.loop.prefetch import TurnPrefetch
from vestry.runtime.providers.contracts import ProviderName
from vestry.runtime.skills.context import skill_invocation_scope
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.skills.skill_tool import skill_tool_handler


class _GoalDiscoveryClient:
    enabled = True

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return {
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "route": "agentic",
                                    "skills": ["goal-builder"],
                                }
                            ),
                        }
                    ],
                }
            ]
        }


def test_goal_builder_manifest_maps_only_to_real_registry_tools() -> None:
    from tests.test_tools_registry_golden import _build_registry

    skills = SkillRegistry.default()
    manifest = skills.get("goal-builder")
    assert manifest is not None
    assert manifest.enabled_by_default is True
    analytical_skill = skills.get("pf-savings-goals")
    assert analytical_skill is not None
    assert manifest.priority > analytical_skill.priority

    tool_names = {tool.name for tool in _build_registry().tool_defs}
    assert set(manifest.allowed_tools) <= tool_names
    assert {
        "Skill",
        "ask_user_question",
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_factor_catalog_read",
        "goal_health_series_read",
        "ledger_accounts_read",
        "quant_get_cashflow",
        "market_fx_rates",
        "propose_goal_definition_change",
        "propose_goal_lifecycle_transition",
        "propose_goal_funding_binding_change",
        "propose_goal_funds_transfer",
        "propose_goal_archive",
    } <= set(manifest.allowed_tools)
    assert "quant_get_goals" not in manifest.allowed_tools
    assert "propose_goal_change" not in manifest.allowed_tools

    files = set(skills.list_source_files("goal-builder"))
    assert files == {
        "SKILL.md",
        "workflow.md",
        "output-contract.md",
        "validation-checklist.md",
    }


@pytest.mark.parametrize("query", ["我想存钱", "我想建一个goal", "我想为旅行攒钱"])
@pytest.mark.asyncio
async def test_goal_builder_is_discoverable_for_simple_intents(
    query: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from vestry.runtime import model_routing
    from vestry.runtime.loop import prefetch as prefetch_module
    from vestry.runtime.skills import registry as skill_registry_module

    manifest = SkillRegistry.default().get("goal-builder")
    assert manifest is not None
    client = _GoalDiscoveryClient()

    def _resolve(_slot: object, *, provider_registry: object):
        del provider_registry
        return client, SimpleNamespace(model="grok-test")

    monkeypatch.setattr(
        model_routing,
        "resolve_provider_client",
        _resolve,
    )
    monkeypatch.setattr(
        skill_registry_module,
        "get_skill_registry",
        lambda: SkillRegistry({manifest.id: manifest}),
    )
    monkeypatch.setattr(
        prefetch_module,
        "get_settings",
        lambda: SimpleNamespace(skill_discovery_enabled=True),
    )

    prefetch = TurnPrefetch.start(
        request=TurnRequest(
            run_id=f"goal-builder-{query}",
            query=query,
            provider=ProviderName.XAI,
        ),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.AGENTIC
    assert plan.recommended_skill_ids == ("goal-builder",)
    assert len(client.calls) == 1
    classifier_prompt = str(client.calls[0]["input"])
    assert query in classifier_prompt
    assert "goal-builder" in classifier_prompt
    assert "creating or revising a Goal definition" in classifier_prompt
    assert "binding or funding a Goal account" in classifier_prompt


@pytest.mark.asyncio
async def test_goal_builder_protocol_loads_without_inlining_companions() -> None:
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="test-actor", memory_service=None):
            result = await skill_tool_handler({"skill": "goal-builder", "args": ""})
    finally:
        reset_active_tool_runtime_state(token)

    assert result.get("error") is not True
    assert result["summary"] == "Learning goal builder skill"
    assert result["available_resources"] == (
        "output-contract.md",
        "validation-checklist.md",
        "workflow.md",
    )
    protocol = result["protocol_markdown"]
    assert protocol.startswith("Base directory for this skill:")
    assert "goal_portfolio_read" in protocol
    assert "Goal definition is immutable" in protocol
    assert "exactly one enabled presentation-primary factor" in protocol
    assert "Never invent a score" in protocol
    assert "Use exactly one terminal proposal" in protocol
    assert "Never call `propose_goal_funds_transfer` unless" in protocol
    assert "workflow.md" in protocol
    assert "Do not combine these into one generic change proposal" not in protocol
    assert "revision replaces the whole definition" not in protocol

    skill_root = Path(result["skill_root"])
    assert (skill_root / "workflow.md").is_file()
    assert (skill_root / "output-contract.md").is_file()
    assert (skill_root / "validation-checklist.md").is_file()
    workflow = (skill_root / "workflow.md").read_text(encoding="utf-8")
    output_contract = (skill_root / "output-contract.md").read_text(encoding="utf-8")
    checklist = (skill_root / "validation-checklist.md").read_text(encoding="utf-8")
    assert "Read authoritative state" in workflow
    assert "Do not combine these into one generic change proposal" in workflow
    assert "do not call a balance tool as a prerequisite to binding" in workflow
    assert "must show the active funding binding" in workflow
    assert "propose_goal_definition_change" in output_contract
    assert "revision replaces the whole definition" in output_contract
    assert "No `status`, `current_status`, `health_score`" in checklist
    assert "proceeds directly to an existing-account binding proposal" in checklist
    assert "generation-time observation snapshot" in checklist
    assert state.invoked_skills[0]["skill_id"] == "goal-builder"


@pytest.mark.asyncio
async def test_goal_builder_companions_load_through_skill_tool() -> None:
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="test-actor", memory_service=None):
            await skill_tool_handler({"skill": "goal-builder"})
            result = await skill_tool_handler(
                {"skill": "goal-builder", "resource": "workflow.md"}
            )
            traversal = await skill_tool_handler(
                {"skill": "goal-builder", "resource": "../travel-budget/SKILL.md"}
            )
    finally:
        reset_active_tool_runtime_state(token)

    assert result.get("error") is not True
    assert result["resource"] == "workflow.md"
    assert "Skill companion resource: workflow.md" in result["protocol_markdown"]
    assert "Read authoritative state" in result["protocol_markdown"]
    assert traversal.get("error") is True
    assert "Unknown or unreadable companion resource" in traversal["summary"]
