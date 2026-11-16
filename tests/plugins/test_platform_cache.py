"""Current plugin views reuse components without cross-actor cache churn."""

from __future__ import annotations

import asyncio
import gc
import hashlib
import json
import weakref
from threading import Event

import pytest
from mcp.types import Tool

from tests.plugins.test_platform_integration import SyntheticManager, install
from vestry.orchestrator import tool_search as search_module
from vestry.orchestrator.tool_contract import ToolCatalogSpec, ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.plugins.platform import runtime as runtime_module
from vestry.plugins.platform.cache import WeightedCache
from vestry.plugins.platform.models import (
    CapabilityPolicy,
    PluginManifest,
    PluginPlatformError,
    SkillComponent,
)
from vestry.plugins.platform.runtime import PluginPlatform
from vestry.plugins.platform.store import PluginStore
from vestry.plugins.platform.transport import (
    ConnectionIdentity,
    ToolCatalog,
    TransportConfig,
)


@pytest.fixture
async def platform(tmp_path):
    instance = PluginPlatform(
        PluginStore(tmp_path),
        SyntheticManager(),
        allowed_http_hosts=("example.test",),
    )
    yield instance
    await instance.close()


def catalog(*, count=10, description="Search records"):
    tools = tuple(
        Tool(
            name=f"search_{index}",
            description=description,
            inputSchema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        )
        for index in range(count)
    )
    revision = hashlib.sha256(
        json.dumps([tool.model_dump(mode="json") for tool in tools]).encode()
    ).hexdigest()
    return ToolCatalog(tools, revision)


def publish(platform, connection, value):
    actor = connection.owner_id
    platform.manager.cache_catalog(
        ConnectionIdentity(
            actor, connection.id, connection.revision, connection.revision, "catalog"
        ),
        platform._config(actor, connection),
        value,
    )


def test_transport_fingerprint_preserves_numeric_timeout_equivalence():
    defaults = TransportConfig(transport="http", url="https://example.test/mcp")
    restored = TransportConfig(
        transport="http",
        url="https://example.test/mcp",
        startup_timeout_seconds=10.0,
        discovery_timeout_seconds=20.0,
        call_timeout_seconds=60.0,
    )
    assert defaults == restored
    assert defaults.fingerprint() == restored.fingerprint()


@pytest.mark.asyncio
async def test_current_view_replaces_prior_revisions_without_retaining_history(
    platform,
):
    installation, connection = install(platform)
    connector = platform.store.get_revision(
        installation.revision_id
    ).manifest.connectors[0]
    base = ToolRegistry(())
    previous = None
    for index in range(8):
        if index:
            connection = platform.store.configure_connection(
                "alice",
                connector,
                connection_id=connection.id,
                expected_revision=connection.revision,
                account_label=f"Account {index}",
            )
        publish(platform, connection, catalog(count=1))
        current = await platform.extend_registry(base, "alice")
        assert current is not previous
        assert len(platform._registries) == 1
        assert len(platform._components) == 1
        assert platform._registries.get(("alice", "personal")).value is current
        if previous is not None:
            assert current.tool_defs[0].name == previous.tool_defs[0].name
            assert current.tool_defs[0].tool_ref != previous.tool_defs[0].tool_ref
        previous = current


@pytest.mark.asyncio
@pytest.mark.parametrize("catalog_slots", [16, 1024])
async def test_thousand_tool_view_recompiles_only_the_changed_component(
    platform, monkeypatch, catalog_slots
):
    monkeypatch.setattr(platform.manager, "_max_catalogs", catalog_slots)
    installed = []
    value = catalog()
    for index in range(100):
        installation, connection = install(platform, package=f"example.records{index}")
        platform.store.save_catalog(
            "alice", connection, json.dumps(value.to_payload()).encode()
        )
        publish(platform, connection, value)
        installed.append((installation, connection))
    compiled = []
    build = runtime_module.build_mcp_tools

    def track_compile(manager, binding, *args, **kwargs):
        compiled.append(binding.installation_id)
        return build(manager, binding, *args, **kwargs)

    monkeypatch.setattr(runtime_module, "build_mcp_tools", track_compile)
    base = ToolRegistry(())
    original = await platform.extend_registry(base, "alice")
    assert len(original.tool_defs) == 1000
    assert len(compiled) == 100
    changed_installation, changed_connection = installed[57]
    compiled.clear()
    rendered = []
    tokenized = []
    render = ToolDef.render_tool
    weighted_terms = search_module._weighted_terms

    def track_render(tool, context=None):
        rendered.append(tool.catalog.namespace)
        return render(tool, context)

    def track_terms(tool):
        tokenized.append(tool.catalog.namespace)
        return weighted_terms(tool)

    monkeypatch.setattr(ToolDef, "render_tool", track_render)
    monkeypatch.setattr(search_module, "_weighted_terms", track_terms)
    monkeypatch.setattr(
        platform.store,
        "read_catalog",
        lambda *_args: pytest.fail("unchanged compiled component reloaded from disk"),
    )
    monkeypatch.setattr(
        platform.manager,
        "seed_catalog",
        lambda *_args: pytest.fail("unchanged compiled component reseeded its catalog"),
    )
    publish(platform, changed_connection, catalog(description="Updated search"))
    updated = await platform.extend_registry(base, "alice")
    assert compiled == [changed_installation.id]
    assert rendered == tokenized == [changed_installation.id] * 10
    assert len(platform._components) == 100
    assert len(platform._registries) == 1
    originals = {tool.name: tool for tool in original.tool_defs}
    assert len(updated.tool_defs) == 1000
    for tool in updated.tool_defs:
        if tool.catalog.namespace == changed_installation.id:
            assert tool is not originals[tool.name]
            assert tool.tool_ref != originals[tool.name].tool_ref
            assert "Updated search" in tool.render_description()
        else:
            assert tool is originals[tool.name]


@pytest.mark.asyncio
async def test_compiled_handlers_release_evicted_mcp_payload_models(
    platform, monkeypatch
):
    monkeypatch.setattr(platform.manager, "_max_catalogs", 1)
    _, connection = install(platform)
    value = catalog(count=1)
    remote_model = weakref.ref(value.tools[0])
    publish(platform, connection, value)
    original = await platform.extend_registry(ToolRegistry(()), "alice")
    assert len(original.tool_defs) == 1
    del value
    _, other = install(platform, actor="bob")
    publish(platform, other, catalog(count=1, description="Another actor"))
    gc.collect()
    assert remote_model() is None
    assert len(platform._components) == 1
    assert original.tool_defs[0].custom_handler is not None


@pytest.mark.asyncio
async def test_disconnected_components_are_removed_from_the_current_cache(platform):
    _, connection = install(platform)
    publish(platform, connection, catalog(count=1))
    base = ToolRegistry(())
    assert len((await platform.extend_registry(base, "alice")).tool_defs) == 1
    assert len(platform._components) == 1
    await platform.disconnect(
        "alice", connection.id, expected_revision=connection.revision
    )
    assert await platform.extend_registry(base, "alice") is base
    assert len(platform._components) == platform._components.size_bytes == 0


@pytest.mark.asyncio
async def test_other_actor_and_same_revision_new_session_keep_current_view(platform):
    alice, alice_connection = install(platform)
    bob, _ = install(platform, actor="bob")
    await platform.refresh("alice", alice.id)
    base = ToolRegistry(())
    original = await platform.extend_registry(base, "alice")
    alice_revision = platform.manager.actor_catalog_revision("alice")

    await platform.refresh("bob", bob.id)
    assert platform.manager.actor_catalog_revision("alice") == alice_revision
    assert await platform.extend_registry(base, "alice") is original
    await platform.manager.discover(
        ConnectionIdentity(
            "alice",
            alice_connection.id,
            alice_connection.revision,
            alice_connection.revision,
            "new-chat-session",
        ),
        platform._config("alice", alice_connection),
        refresh=True,
    )
    assert platform.manager.actor_catalog_revision("alice") == alice_revision
    assert await platform.extend_registry(base, "alice") is original
    assert platform.manager.live_connections == 3


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_view_compilation(platform, monkeypatch):
    _, connection = install(platform)
    publish(platform, connection, catalog())
    entered = Event()
    release = Event()
    compilations = []
    compile_registry = platform._compile_registry

    def paused_compile(base, components):
        compilations.append(1)
        entered.set()
        assert release.wait(5), "test did not release registry compilation"
        return compile_registry(base, components)

    monkeypatch.setattr(platform, "_compile_registry", paused_compile)
    base = ToolRegistry(())
    tasks = [
        asyncio.create_task(platform.extend_registry(base, "alice")) for _ in range(20)
    ]
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        assert len(platform._builds) == 1
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
    finally:
        release.set()
    registries = await asyncio.gather(*tasks[1:])
    assert compilations == [1]
    assert all(registry is registries[0] for registry in registries)
    assert await platform.extend_registry(base, "alice") is registries[0]


@pytest.mark.asyncio
async def test_dynamic_descriptions_remain_live_across_views_and_requests():
    state = {"description": "originalword"}

    def describe(context):
        return f"{state['description']} {context.provider if context else 'catalog'}"

    async def handler(arguments):
        return arguments

    first = ToolRegistry(
        (
            ToolDef(
                name="dynamic_search",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                handler=handler,
                description_builder=describe,
                catalog=ToolCatalogSpec(exposure="searchable"),
                display=ToolDisplaySpec(capability_kind="read"),
            ),
        )
    )
    original_search = search_module.CapabilitySearchHandler(first)
    assert (await original_search({"query": "originalword"}))["results"]
    state["description"] = "updatedword"
    second = ToolRegistry(first.tool_defs)
    current_search = search_module.CapabilitySearchHandler(second)
    assert (await current_search({"query": "updatedword"}))["results"]
    assert not (await current_search({"query": "originalword"}))["results"]
    assert first.tool_defs[0] is second.tool_defs[0]
    assert second.tool_defs[0]._search_document is None
    for provider in ("openai", "anthropic"):
        snapshot = compile_tool_execution_snapshot(
            second, ToolPoolRequest(provider=provider)
        )
        rendered = snapshot.provider_tools((second.tool_defs[0].tool_ref,))
        assert rendered[0]["description"] == f"updatedword {provider}"


def test_weighted_cache_enforces_bytes_and_releases_replaced_entries():
    cache = WeightedCache(max_entries=3, max_bytes=100)
    cache.put("alice", "alice-v1", 40)
    cache.put("bob", "bob-v1", 40)
    assert cache.get("alice") == "alice-v1"
    cache.put("carol", "carol-v1", 40)
    assert cache.get("bob") is None
    assert cache.size_bytes == 80
    cache.put("alice", "alice-v2", 70)
    assert cache.get("carol") is None
    assert cache.get("alice") == "alice-v2"
    assert cache.size_bytes == 70
    cache.put("alice", "oversized", 101)
    assert cache.get("alice") is None
    assert cache.size_bytes == 0
    for index in range(10):
        cache.put(index, index, 1)
        assert len(cache) <= 3
        assert cache.size_bytes <= 100
    cache.discard_where(lambda _key: True)
    assert len(cache) == cache.size_bytes == 0


@pytest.mark.asyncio
async def test_policy_update_during_disk_catalog_seed_cannot_publish_old_view(
    platform, monkeypatch
):
    installation, connection = install(platform)
    connector = platform.store.get_revision(
        installation.revision_id
    ).manifest.connectors[0]
    value = catalog(count=1)
    encoded = json.dumps(value.to_payload()).encode()
    platform.store.save_catalog("alice", connection, encoded)
    cache_catalog = platform.manager.cache_catalog
    updated = None

    def update_during_seed(*args):
        nonlocal updated
        result = cache_catalog(*args)
        if updated is None:
            updated = platform.store.configure_connection(
                "alice",
                connector,
                connection_id=connection.id,
                expected_revision=connection.revision,
                tool_policy=CapabilityPolicy(enabled_tools=()),
            )
            platform.store.save_catalog("alice", updated, encoded)
        return result

    monkeypatch.setattr(platform.manager, "cache_catalog", update_during_seed)
    base = ToolRegistry(())
    registry = await platform.extend_registry(base, "alice")
    assert updated is not None and not updated.tool_policy.allows("search_0")
    assert registry is base
    assert await platform.extend_registry(base, "alice") is base


@pytest.mark.asyncio
async def test_retained_connection_configuration_participates_in_cache_budget(platform):
    installation, connection = install(platform)
    connector = platform.store.get_revision(
        installation.revision_id
    ).manifest.connectors[0]
    connection = platform.store.configure_connection(
        "alice",
        connector.model_copy(update={"env": {"PUBLIC_VALUE": "x" * (128 * 1024)}}),
        connection_id=connection.id,
        expected_revision=connection.revision,
    )
    publish(platform, connection, catalog(count=1))
    platform._components = WeightedCache(max_entries=16, max_bytes=64 * 1024)
    platform._registries = WeightedCache(max_entries=16, max_bytes=64 * 1024)
    registry = await platform.extend_registry(ToolRegistry(()), "alice")
    assert len(registry.tool_defs) == 1
    assert len(platform._components) == len(platform._registries) == 0
    assert platform._components.size_bytes == platform._registries.size_bytes == 0


@pytest.mark.asyncio
async def test_skill_disabled_during_build_is_not_published(platform, monkeypatch):
    from vestry.runtime.skills.registry import SkillRegistry

    revision = platform.store.packages.prepare(
        PluginManifest(
            package_id="example.skill",
            name="Skill package",
            version="1",
            skills=(SkillComponent(id="read", path="read/SKILL.md"),),
        ),
        files={
            "read/SKILL.md": (
                b"---\nname: read\ndescription: Read records\n---\nWorkflow"
            )
        },
    )
    installation = platform.store.install_revision("alice", revision.revision_id)
    base = SkillRegistry({})
    compile_skills = base.with_plugin_skills

    def disable_during_build(*args, **kwargs):
        result = compile_skills(*args, **kwargs)
        platform.store.set_enabled(
            "alice",
            installation.id,
            False,
            expected_generation=installation.generation,
        )
        return result

    monkeypatch.setattr(base, "with_plugin_skills", disable_during_build)
    assert await platform.prepare_skills("alice", base) is base
    assert await platform.prepare_skills("alice", base) is base


@pytest.mark.asyncio
@pytest.mark.parametrize("disk_state", ["stale", "missing", "malformed"])
async def test_evicted_live_catalog_cannot_be_replaced_by_stale_disk_seed(
    platform, monkeypatch, disk_state
):
    _, connection = install(platform)
    _, other_connection = install(platform, actor="bob")
    stale = catalog(count=1, description="Old contract")
    current = catalog(count=1, description="Current contract")
    if disk_state == "stale":
        platform.store.save_catalog(
            "alice", connection, json.dumps(stale.to_payload()).encode()
        )
    elif disk_state == "malformed":
        platform.store.save_catalog("alice", connection, b"{broken json")
    monkeypatch.setattr(platform.manager, "_max_catalogs", 1)
    publish(platform, connection, current)
    known_version = platform.manager.actor_catalog_revision("alice")
    publish(platform, other_connection, current)
    assert (
        platform.manager.latest_catalog("alice", connection.id, connection.revision)
        is None
    )
    base = ToolRegistry(())
    assert await platform.extend_registry(base, "alice") is base
    assert platform.manager.actor_catalog_revision("alice") == known_version
    assert (
        platform.manager.latest_catalog("alice", connection.id, connection.revision)
        is None
    )

    # The same known content becoming available again must replace the incomplete
    # view, without requiring another schema change or a control-plane mutation.
    publish(platform, connection, current)
    recovered = await platform.extend_registry(base, "alice")
    assert len(recovered.tool_defs) == 1
    assert (
        platform.manager.latest_catalog("alice", connection.id, connection.revision)
        == current
    )
    assert platform.manager.discoveries == []


@pytest.mark.asyncio
async def test_refresh_configuration_failure_records_actionable_status(platform):
    _, connection = install(platform)
    platform.allowed_http_hosts = frozenset()
    generation = platform.store.capability_generation("alice")
    with pytest.raises(
        PluginPlatformError, match="plugin_http_destination_not_allowed"
    ):
        await platform.refresh_connection("alice", connection.id)
    current = platform.store.get_connection("alice", connection.id)
    assert current.status == "error"
    assert current.error_code == "plugin_http_destination_not_allowed"
    assert current.revision == connection.revision
    assert platform.store.capability_generation("alice") == generation
    assert platform.manager.discoveries == []
