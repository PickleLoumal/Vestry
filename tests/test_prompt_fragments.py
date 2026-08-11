from __future__ import annotations

import uuid

from vestry.infrastructure.rag.models import CuratedMemory
from vestry.orchestrator.prompts.fragments import (
    ActiveGoalSummary,
    PermissionSummary,
    SessionEnvironment,
    SystemPromptInputs,
    assemble_system_prompt,
)
from vestry.orchestrator.prompts.fragments.environment import (
    render_session_environment_fragment,
)
from vestry.orchestrator.prompts.fragments.goals import render_active_goals_fragment
from vestry.orchestrator.prompts.fragments.permissions import (
    render_permissions_fragment,
)
from vestry.orchestrator.prompts.fragments.user_instructions import (
    render_user_instructions_fragment,
)


def _mem(memory_type, title, body):
    return CuratedMemory(
        id=uuid.uuid4(),
        user_id="u",
        memory_type=memory_type,
        title=title,
        body=body,
        source="user_edit",
    )


def test_user_instructions_groups_profile_and_playbook():
    s = render_user_instructions_fragment(
        SystemPromptInputs(
            user_instructions=(
                _mem("user_profile", "Risk tolerance", "Conservative."),
                _mem("playbook", "Monthly review", "Always check burn rate."),
            )
        )
    )
    assert s is not None
    assert "Conservative." in s and "Always check burn rate." in s


def test_user_instructions_empty_when_none():
    assert render_user_instructions_fragment(SystemPromptInputs()) is None


def test_active_goals_fragment_renders_compact_factor_health():
    s = render_active_goals_fragment(
        SystemPromptInputs(
            active_goals=(
                ActiveGoalSummary(
                    title="Keep liquidity resilient",
                    priority="high",
                    lifecycle_state="paused",
                    health_status="at_risk",
                    availability="partial",
                    weakest_factor_key="liquidity_coverage_months",
                    scope="ledger",
                    enabled_factor_keys=(
                        "liquidity_coverage_months",
                        "savings_rate_percent",
                    ),
                    as_of="2026-08-07",
                ),
            )
        )
    )

    assert s is not None
    assert "## Monitoring Goals" in s
    assert "both active and paused Goals" in s
    assert "Keep liquidity resilient" in s
    assert "priority: high" in s
    assert "lifecycle: paused" in s
    assert "health: at_risk" in s
    assert "availability: partial" in s
    assert "liquidity_coverage_months" in s
    assert "as_of: 2026-08-07" in s
    assert "healthy_boundary" not in s
    assert "critical_boundary" not in s


def test_active_goals_fragment_empty_when_no_active_goals():
    assert render_active_goals_fragment(SystemPromptInputs()) is None


def test_active_goals_fragment_does_not_invent_health_for_funding_only_goal():
    rendered = render_active_goals_fragment(
        SystemPromptInputs(
            active_goals=(
                ActiveGoalSummary(
                    title="Emergency fund",
                    priority="high",
                    lifecycle_state="active",
                    factor_monitoring=False,
                    funding_status="below_target",
                    as_of="2026-08-07",
                ),
            )
        )
    )

    assert rendered is not None
    assert "factor monitoring: none (funding-only)" in rendered
    assert "funding status: below_target" in rendered
    assert "health: unknown" not in rendered
    assert "availability: unavailable" not in rendered


def test_active_goals_fragment_keeps_funding_status_for_combined_goal():
    rendered = render_active_goals_fragment(
        SystemPromptInputs(
            active_goals=(
                ActiveGoalSummary(
                    title="Emergency resilience",
                    priority="high",
                    lifecycle_state="active",
                    factor_monitoring=True,
                    health_status="healthy",
                    availability="available",
                    funding_status="below_target",
                    enabled_factor_keys=("liquidity_coverage_months",),
                    as_of="2026-08-07",
                ),
            )
        )
    )

    assert rendered is not None
    assert "health: healthy" in rendered
    assert "availability: available" in rendered
    assert "funding status: below_target" in rendered


def test_assemble_skips_empty_fragments_and_joins_with_blank_line():
    fragments = [
        lambda _i: "ALPHA",
        lambda _i: None,        # skipped
        lambda _i: "",          # skipped
        lambda _i: "BETA",
    ]
    out = assemble_system_prompt(SystemPromptInputs(), fragments=fragments)
    assert out == "ALPHA\n\nBETA"


def test_assemble_uses_default_registry_when_no_override():
    out = assemble_system_prompt(SystemPromptInputs())
    assert out.strip()  # date + identity at minimum


def test_date_fragment_uses_admission_business_date() -> None:
    out = assemble_system_prompt(
        SystemPromptInputs(
            environment=SessionEnvironment(date_iso="2026-08-05")
        )
    )

    assert "Date: 2026-08-05" in out


def test_permissions_fragment_lists_ask_gated_and_propose_hint():
    s = render_permissions_fragment(
        SystemPromptInputs(
            permissions=PermissionSummary(
                ask_gated_tools=("propose_transaction", "propose_account"),
                has_propose_tools=True,
            )
        )
    )
    assert s is not None
    assert "propose_transaction" in s
    assert "approval" in s.lower()  # "遇审批暂停是正常的"语义


def test_permissions_fragment_empty_when_no_summary():
    assert render_permissions_fragment(SystemPromptInputs()) is None


def test_environment_fragment_renders_present_fields_only():
    s = render_session_environment_fragment(
        SystemPromptInputs(
            environment=SessionEnvironment(
                current_route="/chat",
                active_ledger_id="led_1",
                actor_role="owner",
                mentions=(
                    {
                        "label": "Cash",
                        "currency": "USD",
                        "account_type": "asset",
                        "system_purpose": "goal_funding",
                    },
                ),
            )
        )
    )
    assert s is not None
    assert "/chat" in s and "led_1" in s and "owner" in s and "Cash" in s
    assert "Goal-owned funding account" in s


def test_environment_fragment_empty_when_no_fields():
    assert (
        render_session_environment_fragment(
            SystemPromptInputs(environment=SessionEnvironment())
        )
        is None
    )
    assert render_session_environment_fragment(SystemPromptInputs()) is None
