"""Specialized write skills load with native tools and their domain contracts."""

from __future__ import annotations

import pytest

from vestry.runtime.skills.registry import SkillRegistry


@pytest.mark.parametrize(
    "skill_id", ["installment-plans", "subscription-editor", "goal-builder"]
)
def test_write_skill_uses_available_native_tools(skill_id: str) -> None:
    from tests.test_tools_registry_golden import _build_registry
    from vestry.orchestrator.tool_pool import ToolPoolRequest, is_tool_admitted

    skills = SkillRegistry.default()
    manifest = skills.get(skill_id)
    assert manifest is not None
    assert manifest.priority >= 90
    registry = _build_registry()
    for unlimited in (False, True):
        request = ToolPoolRequest(mode="chat", unlimited=unlimited)
        admitted = {
            tool.name for tool in registry.tool_defs if is_tool_admitted(tool, request)
        }
        assert set(manifest.allowed_tools) <= admitted
    assert {"Skill", "ask_user_question", "analysis_exec"} <= set(
        manifest.allowed_tools
    )
    assert "vql_propose" not in skills.load_body(skill_id)


def test_installment_skill_exposes_amount_and_fee_contract() -> None:
    body = SkillRegistry.default().load_body("installment-plans")
    assert body is not None
    for field in (
        "amount_basis",
        "repayment_total",
        "repayment_per_period",
        "principal_total",
        "principal_per_period",
        "fee_basis",
        "regular_payment_amount",
        "exclude_from_budget=true",
        "exclude_from_ei=true",
        "first_payment_date",
    ):
        assert f"`{field}`" in body


def test_subscription_skill_exposes_schedule_and_identity_contract() -> None:
    body = SkillRegistry.default().load_body("subscription-editor")
    assert body is not None
    for field in (
        "subscription_id",
        "as_of",
        "active_only=false",
        "schedule_change",
        "subscription_date",
    ):
        assert f"`{field}`" in body
