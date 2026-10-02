from __future__ import annotations

from vestry.orchestrator.prompts.fragments import (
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


def _goal_portfolio(*, factors=True, funding=False):
    return {
        "as_of": "2026-08-07",
        "goals": [
            {
                "lifecycle_state": "paused",
                "definition": {
                    "title": "Keep liquidity resilient",
                    "priority": "high",
                    "factors": [
                        {"id": "f1", "metric_key": "liquidity_coverage_months"},
                        {"id": "f2", "metric_key": "savings_rate_percent"},
                        {"id": "f3", "metric_key": "net_worth", "enabled": False},
                    ]
                    if factors
                    else [],
                },
                "assessment": {
                    "health": "at_risk",
                    "availability": "partial",
                    "weakest_factor_rule_id": "f1",
                    "data_as_of": "2026-08-07",
                }
                if factors
                else None,
                "funding": {"status": "below_target"} if funding else None,
            }
        ],
    }


def test_active_goals_fragment_renders_compact_factor_health():
    s = render_active_goals_fragment(
        SystemPromptInputs(goal_portfolio=_goal_portfolio())
    )
    assert s is not None
    for text in (
        "## Monitoring Goals",
        "both active and paused Goals",
        "Keep liquidity resilient",
        "priority: high",
        "lifecycle: paused",
        "health: at_risk",
        "availability: partial",
        "liquidity_coverage_months",
        "as_of: 2026-08-07",
        "weakest factor: liquidity_coverage_months",
    ):
        assert text in s
    assert "net_worth" not in s
    assert "healthy_boundary" not in s
    assert "critical_boundary" not in s


def test_active_goals_fragment_empty_when_no_active_goals():
    assert render_active_goals_fragment(SystemPromptInputs()) is None
    assert (
        render_active_goals_fragment(SystemPromptInputs(goal_portfolio={"goals": []}))
        is None
    )


def test_active_goals_fragment_does_not_invent_health_for_funding_only_goal():
    rendered = render_active_goals_fragment(
        SystemPromptInputs(goal_portfolio=_goal_portfolio(factors=False, funding=True))
    )
    assert "factor monitoring: none (funding-only)" in rendered
    assert "funding status: below_target" in rendered
    assert "health: unknown" not in rendered
    assert "availability: unavailable" not in rendered


def test_active_goals_fragment_keeps_funding_status_for_combined_goal():
    rendered = render_active_goals_fragment(
        SystemPromptInputs(goal_portfolio=_goal_portfolio(funding=True))
    )
    assert "health: at_risk" in rendered
    assert "availability: partial" in rendered
    assert "funding status: below_target" in rendered


def test_assemble_skips_empty_fragments_and_joins_with_blank_line():
    fragments = [
        lambda _i: "ALPHA",
        lambda _i: None,  # skipped
        lambda _i: "",  # skipped
        lambda _i: "BETA",
    ]
    out = assemble_system_prompt(SystemPromptInputs(), fragments=fragments)
    assert out == "ALPHA\n\nBETA"


def test_assemble_uses_default_registry_when_no_override():
    out = assemble_system_prompt(SystemPromptInputs())
    assert out.strip()  # date + identity at minimum


def test_date_fragment_uses_admission_business_date() -> None:
    out = assemble_system_prompt(
        SystemPromptInputs(environment=SessionEnvironment(date_iso="2026-08-05"))
    )

    from vestry.prompts.date_header import get_date_header

    assert get_date_header("2026-08-05") in out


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
