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
from vestry.orchestrator.prompts.fragments.permissions import (
    render_permissions_fragment,
)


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
    assert "existing batch input" in s
    assert "separate explanations" in s
    assert "explanatory paragraphs between blocks" in s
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


def test_unlimited_changes_command_transport_not_financial_identity():
    from vestry.orchestrator.prompts.fragments.sections import identity_fragment

    normal = SystemPromptInputs(permissions=PermissionSummary(has_propose_tools=True))
    unlimited = SystemPromptInputs(permissions=PermissionSummary(unlimited=True))
    assert identity_fragment(normal) == identity_fragment(unlimited)
    assert "financial-planning skill" in identity_fragment(unlimited)
    assert "proposal cards" in render_permissions_fragment(unlimited)
    assert "answer_token" not in identity_fragment(unlimited)
