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


def test_active_goals_fragment_renders_compact_hard_guardrails():
    s = render_active_goals_fragment(
        SystemPromptInputs(
            active_goals=(
                ActiveGoalSummary(
                    title="Keep runway above 5 months",
                    priority="critical",
                    scope="ledger",
                    primary_metric="survival_runway.months >= 5 months",
                    current_status="at_risk",
                    guardrails=(
                        "savings_rate >= 20%",
                        "expense volatility not high",
                    ),
                ),
            )
        )
    )

    assert s is not None
    assert "## Active Goal Guardrails" in s
    assert "hard constraints" in s
    assert "Keep runway above 5 months" in s
    assert "critical" in s
    assert "survival_runway.months >= 5 months" in s
    assert "savings_rate >= 20%" in s


def test_active_goals_fragment_empty_when_no_active_goals():
    assert render_active_goals_fragment(SystemPromptInputs()) is None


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
                mentions=({"label": "Cash", "currency": "USD"},),
            )
        )
    )
    assert s is not None
    assert "/chat" in s and "led_1" in s and "owner" in s and "Cash" in s


def test_environment_fragment_empty_when_no_fields():
    assert (
        render_session_environment_fragment(
            SystemPromptInputs(environment=SessionEnvironment())
        )
        is None
    )
    assert render_session_environment_fragment(SystemPromptInputs()) is None
