import pytest

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.orchestrator.prompts.fragments.environment import (
    render_session_environment_fragment,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import _derive_session_environment
from vestry.runtime.plugin_mentions import PLUGIN_MENTION_DEFINITIONS
from vestry.runtime.skills.registry import SkillRegistry


def test_every_mentionable_plugin_maps_to_installed_capabilities() -> None:
    registry = SkillRegistry.default()

    assert PLUGIN_MENTION_DEFINITIONS
    for definition in PLUGIN_MENTION_DEFINITIONS.values():
        if definition.skill_name:
            assert registry.get(definition.skill_name) is not None
        else:
            from vestry.orchestrator.tools.gmail import make_gmail_tools

            assert definition.plugin_namespace == "gmail"
            assert all(
                tool.catalog.namespace == "gmail" for tool in make_gmail_tools(None)
            )


@pytest.mark.parametrize(
    ("plugin_id", "label", "skill"),
    [
        ("budget", "Budget", "budget-reallocation"),
        ("pdf", "PDF", "pdf"),
        ("spreadsheets", "Spreadsheets", "spreadsheets"),
    ],
)
def test_plugin_mention_survives_turn_context_round_trip_and_activates_skill(
    plugin_id, label, skill
) -> None:
    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-1",
        query="Help me plan this month with @Budget",
        provider="glm",
        provider_model="glm-5.2",
        session_id="session-1",
        actor="user-1",
        user_id="user-1",
        mentions=[
            {
                "type": "plugin",
                "id": plugin_id,
                "label_snapshot": label,
                "skill_name": skill,
            }
        ],
    )

    restored = TurnContextSnapshot.from_turn_request(context.to_turn_request())

    assert restored.mentions == context.mentions
    assert restored.mentioned_account_ids == ()
    fragment = render_session_environment_fragment(
        SystemPromptInputs(environment=_derive_session_environment(restored))
    )
    assert fragment is not None
    assert f"Referenced plugin: {label}" in fragment
    assert f"runtime skill: {skill}" in fragment
    assert "load and use that skill" in fragment


def test_untrusted_plugin_mention_without_server_skill_mapping_is_dropped() -> None:
    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-2",
        query="@Unknown",
        provider="glm",
        provider_model=None,
        session_id="session-1",
        actor="user-1",
        mentions=[
            {
                "type": "plugin",
                "id": "unknown",
                "label_snapshot": "Unknown",
            }
        ],
    )

    assert context.mentions == ()
