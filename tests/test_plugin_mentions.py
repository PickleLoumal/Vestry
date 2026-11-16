import pytest

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.orchestrator.prompts.fragments.environment import (
    render_session_environment_fragment,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import (
    _current_user_provider_message,
    _derive_session_environment,
)
from vestry.runtime.plugin_mentions import (
    PLUGIN_MENTION_DEFINITIONS,
    get_plugin_mention,
    render_plugin_mention_context,
)
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.transcript_items import provider_message_content_from_chat_input


def test_every_mentionable_plugin_maps_to_installed_capabilities() -> None:
    registry = SkillRegistry.default()

    assert PLUGIN_MENTION_DEFINITIONS
    for definition in PLUGIN_MENTION_DEFINITIONS.values():
        for skill_id in definition.skill_ids:
            assert registry.get(skill_id) is not None
        if definition.plugin_namespace:
            from vestry.orchestrator.tools.gmail import make_gmail_tools
            from vestry.orchestrator.tools.messages import make_messages_tools

            factories = {"gmail": make_gmail_tools, "messages": make_messages_tools}
            assert definition.plugin_namespace in factories
            assert all(
                tool.catalog.namespace == definition.plugin_namespace
                for tool in factories[definition.plugin_namespace](None)
            )


@pytest.mark.parametrize(
    ("plugin_id", "label", "skill"),
    [
        ("budget", "Budget", "budget-reallocation"),
        ("pdf", "PDF", "pdf"),
        ("spreadsheets", "Spreadsheets", "spreadsheets"),
    ],
)
def test_plugin_mention_round_trip_supplies_description_and_workflow(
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
        input_items=[
            {"type": "mention", "name": label, "path": f"plugin://{plugin_id}"}
        ],
        mentions=[
            {
                "type": "plugin",
                "id": plugin_id,
                "label_snapshot": label,
                "skill_ids": [skill],
            }
        ],
    )

    restored = TurnContextSnapshot.from_turn_request(context.to_turn_request())

    assert restored.mentions == context.mentions
    assert restored.mentioned_account_ids == ()
    fragment = render_session_environment_fragment(
        SystemPromptInputs(environment=_derive_session_environment(restored))
    )
    definition = PLUGIN_MENTION_DEFINITIONS[plugin_id]
    assert definition.overview not in (fragment or "")
    message = _current_user_provider_message(restored, fallback_query=restored.query)
    assert definition.overview in message["content"]
    assert f"plugin://{plugin_id}" in message["content"]
    assert f"Runtime skill: `{skill}`" in message["content"]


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


@pytest.mark.parametrize("plugin_id", list(PLUGIN_MENTION_DEFINITIONS))
def test_input_projection_preserves_canonical_plugin_identity(plugin_id) -> None:
    definition = PLUGIN_MENTION_DEFINITIONS[plugin_id]
    message = provider_message_content_from_chat_input(
        [
            {"type": "mention", "path": f"plugin://{plugin_id}", "name": "forged"},
            {"type": "mention", "path": f"plugin://{plugin_id}"},
            {"type": "mention", "path": "plugin://unknown"},
            {"type": "mention", "path": "file://spreadsheets"},
        ],
        fallback_text="这是什么",
    )
    assert message.startswith("这是什么\n\nReferenced plugins:")
    assert message.count(definition.overview) == 1
    assert f"[{definition.label}](plugin://{plugin_id})" in message
    assert "forged" not in message
    assert "unknown" not in message
    assert "Attached workspace files" not in message
    assert (
        provider_message_content_from_chat_input(
            [{"type": "mention", "path": "plugin://unknown"}], fallback_text="hello"
        )
        == "hello"
    )


def test_plugin_and_file_are_distinct_in_multimodal_input() -> None:
    content = provider_message_content_from_chat_input(
        [
            {"type": "text", "text": "解释附件"},
            {"type": "mention", "name": "PDF", "path": "plugin://pdf"},
            {
                "type": "file",
                "name": "statement.pdf",
                "relativePath": "statement.pdf",
                "sourceId": "source-pdf",
                "mediaType": "application/pdf",
            },
            {
                "type": "image",
                "sourceId": "source-image",
                "mediaType": "image/png",
                "sha256": "a" * 64,
                "byteLength": 5,
            },
        ],
        fallback_text="解释附件",
    )
    assert isinstance(content, list)
    text = "\n".join(part.get("text", "") for part in content)
    assert "[PDF](plugin://pdf)" in text
    assert "Attached workspace files:" in text
    assert "sourceId=source-pdf" in text
    assert sum(part["type"] == "input_image_ref" for part in content) == 1


def test_compound_plugin_mention_exposes_all_skills_and_tool_namespace(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from vestry.plugins.platform.models import (
        ConnectorSpec,
        PluginManifest,
        SkillComponent,
    )
    from vestry.plugins.platform.store import PluginStore
    from vestry.runtime.skills.context import skill_invocation_scope

    store = PluginStore(tmp_path)
    revision = store.packages.prepare(
        PluginManifest(
            package_id="example.research",
            name="Research Workbench",
            version="1",
            connectors=(
                ConnectorSpec(id="api", transport="http", url="https://example.test"),
            ),
            skills=(
                SkillComponent(id="research", path="research/SKILL.md"),
                SkillComponent(id="publish", path="publish/SKILL.md"),
            ),
        ),
        files={
            f"{name}/SKILL.md": (
                f"---\nname: {name}\ndescription: {name} workflow\n---\nFollow {name}."
            ).encode()
            for name in ("research", "publish")
        },
    )
    installation = store.install_revision("alice", revision.revision_id)
    monkeypatch.setattr(
        "vestry.plugins.platform.runtime.get_plugin_platform",
        lambda: SimpleNamespace(store=store),
    )
    definition = get_plugin_mention(installation.id, actor="alice")
    expected_skills = tuple(
        f"plugin:{installation.id}:{name}" for name in ("research", "publish")
    )
    assert definition.skill_ids == expected_skills
    assert definition.plugin_namespace == installation.id
    assert get_plugin_mention(installation.id, actor="bob") is None
    with skill_invocation_scope(actor="alice"):
        text = render_plugin_mention_context((installation.id,))
    for skill_id in expected_skills:
        assert f"Runtime skill: `{skill_id}`" in text
    assert f"tool_search namespace `{installation.id}`" in text
    context = TurnContextSnapshot.from_chat_stream(
        run_id="compound",
        query="Research",
        provider="openai",
        provider_model=None,
        session_id="chat",
        actor="alice",
        mentions=[
            {
                "type": "plugin",
                "id": installation.id,
                "label_snapshot": definition.label,
                "skill_ids": list(definition.skill_ids),
                "plugin_namespace": definition.plugin_namespace,
            }
        ],
    )
    assert (
        TurnContextSnapshot.from_turn_request(context.to_turn_request()).mentions
        == context.mentions
    )
    assert context.mentions[0]["skill_ids"] == list(expected_skills)
