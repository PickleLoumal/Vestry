import hashlib
from dataclasses import replace

import pytest

from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.skills import registry as registry_module
from vestry.runtime.skills.catalog_formatter import format_skill_catalog_markdown
from vestry.runtime.skills.constants import DEFAULT_SKILL_LISTING_CHAR_BUDGET
from vestry.runtime.skills.context import skill_invocation_scope
from vestry.runtime.skills.loader import validate_plugin_skill_files
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import PluginSkillSource, SkillRegistry
from vestry.runtime.skills.skill_tool import skill_tool_handler


def catalog(size):
    return SkillRegistry(
        {
            f"vendor-{index:04d}-business-workflow": SkillManifest(
                id=f"vendor-{index:04d}-business-workflow",
                display_name=f"Business workflow {index}",
                description="Financial business workflows",
                when_to_use="Use for business planning and cash flow analysis",
            )
            for index in range(size)
        }
    )


def source(tmp_path, *, owner="alice", installation="install-one", name="search"):
    root = tmp_path / installation / name
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(
        "---\nname: Search\ndescription: Find business records\n---\n"
        "Read and validate business records.\n",
        encoding="utf-8",
    )
    return PluginSkillSource(
        owner_id=owner,
        installation_id=installation,
        package_id="publisher.business",
        revision="revision-one",
        skill_name=name,
        root=root,
    )


@pytest.mark.parametrize("size", [1000, 3000])
@pytest.mark.asyncio
async def test_hard_prompt_budget_preserves_search_access_to_omitted_skills(size):
    registry = catalog(size)
    prompt = format_skill_catalog_markdown(registry)
    assert len(prompt) <= DEFAULT_SKILL_LISTING_CHAR_BUDGET
    assert 'action="search"' in prompt
    last_id = f"vendor-{size - 1:04d}-business-workflow"
    assert f"`{last_id}`" not in prompt
    with skill_invocation_scope(actor="alice", registry=registry):
        result = await skill_tool_handler({"action": "search", "query": last_id})
    assert result["results"][0]["skill_id"] == last_id
    assert "protocol_markdown" not in result


@pytest.mark.asyncio
async def test_skill_search_pages_filter_assignment_before_counting():
    registry = catalog(100)
    allowed = tuple(f"vendor-{index:04d}-business-workflow" for index in (2, 5, 8))
    with skill_invocation_scope(
        actor="alice", registry=registry, allowed_skill_ids=allowed
    ):
        first = await skill_tool_handler({"action": "search", "limit": 2})
        second = await skill_tool_handler(
            {"action": "search", "limit": 2, "offset": first["next_offset"]}
        )
        missing = await skill_tool_handler({"action": "search", "query": "unrelated"})
    assert first["total"] == second["total"] == 3
    assert [item["skill_id"] for item in first["results"] + second["results"]] == list(
        allowed
    )
    assert second["next_offset"] is None
    assert missing["results"] == []


@pytest.mark.asyncio
async def test_plugin_skills_are_namespaced_owned_and_loaded_from_their_package(
    tmp_path,
):
    first = source(tmp_path)
    second = source(tmp_path, installation="install-two")
    (first.root / "workflow.md").write_text("Companion details", encoding="utf-8")
    registry = SkillRegistry({}).with_plugin_skills("alice", [first, second])
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="alice", registry=registry):
            # Existing nested turn scopes inherit the actor's overlay.
            with skill_invocation_scope(actor="alice"):
                found = await skill_tool_handler(
                    {"action": "search", "query": "records"}
                )
                loaded = await skill_tool_handler({"skill": first.canonical_id})
                companion = await skill_tool_handler(
                    {"skill": first.canonical_id, "resource": "workflow.md"}
                )
            with skill_invocation_scope(actor="bob"):
                hidden = await skill_tool_handler({"skill": first.canonical_id})
        assert {item["skill_id"] for item in found["results"]} == {
            first.canonical_id,
            second.canonical_id,
        }
        assert loaded["skill_root"] == str(first.root)
        assert "Read and validate" in loaded["protocol_markdown"]
        assert "Companion details" not in loaded["protocol_markdown"]
        assert "Companion details" in companion["protocol_markdown"]
        assert hidden["error"]
        assert registry.get("Search") is None
    finally:
        reset_active_tool_runtime_state(token)
    with (
        pytest.raises(ValueError, match="another actor"),
        skill_invocation_scope(actor="bob", registry=registry),
    ):
        pass
    with pytest.raises(ValueError, match="another actor"):
        SkillRegistry({}).with_plugin_skills("bob", [first])


def test_bad_plugin_skill_does_not_remove_other_packages(tmp_path):
    valid = source(tmp_path)
    invalid = source(tmp_path, installation="broken")
    (invalid.root / "SKILL.md").write_text("---\nname: [\n---\nBroken\n")
    registry = SkillRegistry({}).with_plugin_skills("alice", [valid, invalid])
    assert registry.get(valid.canonical_id)
    assert registry.get(invalid.canonical_id) is None
    assert registry.rejected_sources == {invalid.canonical_id: "invalid_plugin_skill"}


def test_plugin_skill_changed_entry_and_outside_companion_fail_closed(tmp_path):
    component = source(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("Private outside content")
    (component.root / "escape.md").symlink_to(outside)
    registry = SkillRegistry({}).with_plugin_skills("alice", [component])
    assert "escape.md" not in registry.list_source_files(component.canonical_id)
    assert (
        registry.load_source_file_markdown(component.canonical_id, "../outside.md")
        is None
    )
    (component.root / "SKILL.md").write_text("Changed after revision was loaded")
    assert registry.load_body(component.canonical_id) is None


def test_plugin_skill_pins_companions_and_validates_supplied_package_digests(tmp_path):
    component = source(tmp_path)
    companion = component.root / "workflow.md"
    companion.write_text("Approved companion")
    digests = {
        file.name: hashlib.sha256(file.read_bytes()).hexdigest()
        for file in component.root.glob("*.md")
    }
    component = replace(component, file_digests=digests)
    registry = SkillRegistry({}).with_plugin_skills("alice", [component])
    assert registry.load_source_file_markdown(component.canonical_id, "workflow.md")
    companion.write_text("Changed instructions")
    assert (
        registry.load_source_file_markdown(component.canonical_id, "workflow.md")
        is None
    )
    (component.root / "new.md").write_text("Unregistered instructions")
    assert "new.md" not in registry.list_source_files(component.canonical_id)
    assert registry.load_source_file_markdown(component.canonical_id, "new.md") is None
    rejected = SkillRegistry({}).with_plugin_skills("alice", [component])
    assert rejected.get(component.canonical_id) is None


@pytest.mark.asyncio
async def test_disabled_plugin_skill_is_rechecked_before_active_acknowledgement(
    tmp_path,
):
    enabled = True
    component = replace(source(tmp_path), is_available=lambda: enabled)
    registry = SkillRegistry({}).with_plugin_skills("alice", [component])
    token = set_active_tool_runtime_state(ToolRuntimeState())
    try:
        with skill_invocation_scope(actor="alice", registry=registry):
            assert not (
                await skill_tool_handler({"skill": component.canonical_id})
            ).get("error")
            enabled = False
            denied = await skill_tool_handler({"skill": component.canonical_id})
            assert denied["error"]
            assert "already_active" not in denied
            assert (
                registry_module.get_skill_registry(builtin_only=True).owner_id is None
            )
    finally:
        reset_active_tool_runtime_state(token)


def test_native_registry_hot_path_does_not_rescan_library(monkeypatch):
    registry_module.clear_skill_registry_cache()
    try:
        first = registry_module.get_skill_registry()
        monkeypatch.setattr(
            registry_module,
            "_skill_library_fingerprint",
            lambda: pytest.fail("hot registry lookup scanned the whole skill library"),
        )
        assert registry_module.get_skill_registry() is first
    finally:
        registry_module.clear_skill_registry_cache()


@pytest.mark.parametrize(
    "arguments", [{"limit": 0}, {"offset": -1}, {"limit": True}, {"resource": "a.md"}]
)
@pytest.mark.asyncio
async def test_invalid_skill_search_inputs_are_rejected(arguments):
    result = await skill_tool_handler({"action": "search", **arguments})
    assert result["error"]


@pytest.mark.asyncio
async def test_plugin_skill_search_preserves_package_and_component_identity(tmp_path):
    acme = replace(
        source(tmp_path), package_name="Acme", component_name="Revenue planning"
    )
    other = replace(
        source(tmp_path, installation="other"),
        package_id="publisher.other",
        package_name="Other",
    )
    registry = SkillRegistry({}).with_plugin_skills("alice", [acme, other])
    with skill_invocation_scope(actor="alice", registry=registry):
        named = await skill_tool_handler({"action": "search", "query": "Acme"})
        component = await skill_tool_handler({"action": "search", "query": "Revenue"})
        filtered = await skill_tool_handler(
            {
                "action": "search",
                "package_id": acme.package_id,
                "installation_id": acme.installation_id,
            }
        )
    for result in (named, component, filtered):
        assert result["total"] == 1
        item = result["results"][0]
        assert item["skill_id"] == acme.canonical_id
        assert item["package_name"] == "Acme"
        assert item["package_id"] == acme.package_id
        assert item["component_id"] == "search"
        assert item["installation_id"] == acme.installation_id


_PORTABLE_SKILL_ENTRY = b"---\nname: Search\ndescription: Search records\n---\nProtocol"


@pytest.mark.parametrize(
    "files",
    [
        {"SKILL.md": b"A body without frontmatter"},
        {"SKILL.md": b"---\nname: [\n---\nProtocol"},
        {"SKILL.md": b"---\nname: Search\ndescription: Search records\n---\n"},
        {"workflow.md": b"Missing entry"},
        {"SKILL.md": _PORTABLE_SKILL_ENTRY, "workflow.md": b"\xff"},
        {"SKILL.md": _PORTABLE_SKILL_ENTRY, "workflow.md": b"x" * 48001},
        {"SKILL.md": _PORTABLE_SKILL_ENTRY, "../outside.md": b"Outside"},
    ],
)
def test_portable_skill_contract_rejects_invalid_entry_or_companion(files):
    with pytest.raises(ValueError):
        validate_plugin_skill_files(files, canonical_id="search", revision="candidate")


@pytest.mark.parametrize("companion_first", [False, True])
@pytest.mark.asyncio
async def test_durable_skill_restore_cannot_mix_package_revisions(
    tmp_path, companion_first
):
    from vestry.plugins.platform.models import PluginManifest, SkillComponent
    from vestry.plugins.platform.runtime import PluginPlatform
    from vestry.plugins.platform.store import PluginStore

    store = PluginStore(tmp_path / "platform")
    platform = PluginPlatform(store)

    def publish(version):
        revision = store.packages.prepare(
            PluginManifest(
                package_id="example.acme",
                name="Acme",
                version=version,
                skills=(SkillComponent(id="plan", path="plan/SKILL.md"),),
            ),
            files={
                "plan/SKILL.md": (
                    "---\nname: plan\ndescription: Plan work\n---\n"
                    f"Complete entry protocol {version}."
                ).encode(),
                "plan/workflow.md": f"Companion protocol {version}.".encode(),
            },
        )
        installation = store.install_revision("alice", revision.revision_id)
        return revision, installation

    first_revision, installation = publish("v1")
    skill_id = f"plugin:{installation.id}:plan"
    original_registry = platform.skill_registry("alice", SkillRegistry({}))
    original_state = ToolRuntimeState()
    token = set_active_tool_runtime_state(original_state)
    try:
        with skill_invocation_scope(actor="alice", registry=original_registry):
            loaded = await skill_tool_handler({"skill": skill_id})
        assert "Complete entry protocol v1" in loaded["protocol_markdown"]
    finally:
        reset_active_tool_runtime_state(token)

    restored = ToolRuntimeState.from_dict(original_state.to_dict())
    second_revision, same_installation = publish("v2")
    assert same_installation.id == installation.id
    new_registry = platform.skill_registry("alice", SkillRegistry({}))
    token = set_active_tool_runtime_state(restored)
    try:
        with skill_invocation_scope(actor="alice", registry=new_registry):
            if companion_first:
                rejected = await skill_tool_handler(
                    {"skill": skill_id, "resource": "workflow.md"}
                )
                assert rejected["error_code"] == "skill_revision_changed"
                assert "protocol_markdown" not in rejected
                assert skill_id not in restored.active_skills
            loaded = await skill_tool_handler({"skill": skill_id})
            assert not loaded.get("already_active")
            assert "Complete entry protocol v2" in loaded["protocol_markdown"]
            assert loaded["version"] == second_revision.revision_id
            repeated = await skill_tool_handler({"skill": skill_id})
            assert repeated["already_active"]
            assert repeated["version"] == second_revision.revision_id
            companion = await skill_tool_handler(
                {"skill": skill_id, "resource": "workflow.md"}
            )
            assert "Companion protocol v2" in companion["protocol_markdown"]
            assert companion["version"] == second_revision.revision_id
        assert [item["version"] for item in restored.invoked_skills] == [
            first_revision.revision_id,
            second_revision.revision_id,
        ]
    finally:
        reset_active_tool_runtime_state(token)
