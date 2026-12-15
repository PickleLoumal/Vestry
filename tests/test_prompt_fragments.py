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
                ledger_tools=("vql_propose",),
            )
        )
    )
    assert s is not None
    assert "Batch related changes" in s
    assert "separate approval decisions" in s
    assert "propose_transaction" in s
    assert "approval" in s.lower()  # "遇审批暂停是正常的"语义


def test_permissions_fragment_empty_when_no_summary():
    assert render_permissions_fragment(SystemPromptInputs()) is None


def test_read_tool_permissions_do_not_advertise_unavailable_proposals():
    prompt = render_permissions_fragment(
        SystemPromptInputs(
            permissions=PermissionSummary(ask_gated_tools=("plugin_read",))
        )
    )
    assert "plugin_read" in prompt
    assert "vql_propose" not in prompt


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

    normal = SystemPromptInputs(
        permissions=PermissionSummary(ledger_tools=("vql_propose",))
    )
    unlimited = SystemPromptInputs(
        permissions=PermissionSummary(ledger_tools=("vql_write",))
    )
    assert identity_fragment(normal) == identity_fragment(unlimited)
    assert "personal wealth adviser" in identity_fragment(unlimited)
    assert "vql_write" in render_permissions_fragment(unlimited)
    assert "answer_token" not in identity_fragment(unlimited)


def test_ledger_workflows_follow_tools_exposed_to_the_model():
    from dataclasses import replace

    from tests.test_tools_registry_golden import _build_registry
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.runtime.loop.execution import _derive_permission_summary

    snapshot = _build_registry()
    assert "vql_propose" in {tool.name for tool in snapshot.exposed_tool_defs}
    summary = _derive_permission_summary(snapshot)
    assert "vql_propose" in summary.ledger_tools
    prompt = render_permissions_fragment(SystemPromptInputs(permissions=summary))
    assert "transaction.defaults" not in prompt
    assert "vql_propose" in prompt
    assert "approval card" in prompt

    for request in (
        replace(snapshot.request, disabled_tool_names=frozenset({"vql_propose"})),
        replace(snapshot.request, unlimited=True),
        replace(
            snapshot.request,
            mode="automation",
            enabled_tool_names=frozenset({"analysis_exec"}),
        ),
    ):
        restricted = compile_tool_execution_snapshot(snapshot.registry, request)
        assert "vql_propose" not in _derive_permission_summary(restricted).ledger_tools

    restricted = compile_tool_execution_snapshot(
        snapshot.registry,
        replace(
            snapshot.request,
            unlimited=True,
            disabled_tool_names=frozenset({"vql_write"}),
        ),
    )
    summary = _derive_permission_summary(restricted)
    assert "vql_write" not in summary.ledger_tools
    assert "vql_write" not in (
        render_permissions_fragment(SystemPromptInputs(permissions=summary)) or ""
    )
