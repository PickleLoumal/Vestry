"""Installed plugins use the ordinary registry, policy, runtime and scheduler."""

from __future__ import annotations

import asyncio
import base64
import json
from contextlib import asynccontextmanager
from contextvars import ContextVar

import pytest
from mcp.types import (
    CallToolResult,
    ListToolsResult,
    TextContent,
    Tool,
    ToolAnnotations,
)

from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_outcome import ToolOutcomeKind
from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    ToolPermissionResolution,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tool_scheduler import (
    BufferedToolCall,
    SchedulerToolResult,
    ToolSchedulerV2,
)
from vestry.plugins.platform.models import (
    CapabilityPolicy,
    ConnectorSpec,
    PluginManifest,
    PluginPlatformError,
    SkillComponent,
)
from vestry.plugins.platform.runtime import PluginPlatform
from vestry.plugins.platform.store import PluginStore
from vestry.plugins.platform.transport import (
    ConnectionIdentity,
    McpConnectionManager,
)
from vestry.runtime.loop.model_loop import _call_with_resolution


class SyntheticManager(McpConnectionManager):
    def __init__(self):
        self.discoveries = []
        self.invocations = []
        self.remote_tools = {}
        self._invocation = ContextVar("synthetic_mcp_invocation")
        manager = self

        class Session:
            def __init__(self, config):
                self.config = config

            async def initialize(self):
                return None

            async def list_tools(self, cursor=None):
                assert cursor is None
                tools = manager.remote_tools.get(self.config.url)
                if tools is None:
                    tools = (
                        Tool(
                            name="issues.search",
                            description="Search records",
                            inputSchema={
                                "type": "object",
                                "properties": {"query": {"type": "string"}},
                                "required": ["query"],
                                "additionalProperties": False,
                            },
                            annotations=ToolAnnotations(
                                readOnlyHint=True, destructiveHint=False
                            ),
                        ),
                    )
                return ListToolsResult(tools=list(tools))

            async def call_tool(self, _name, _arguments):
                manager.invocations.append(manager._invocation.get())
                return CallToolResult(
                    content=[TextContent(type="text", text="An external record")],
                    structuredContent={"records": ["synthetic"]},
                )

        @asynccontextmanager
        async def factory(config, _changed, **_options):
            yield Session(config)

        super().__init__(session_factory=factory)

    async def discover(self, identity, config, *, refresh=False):
        self.discoveries.append((identity, config))
        return await super().discover(identity, config, refresh=refresh)

    async def call_tool(
        self, identity, config, name, arguments, *, expected_revision, before_call=None
    ):
        token = self._invocation.set(
            (identity, config, name, arguments, expected_revision)
        )
        try:
            return await super().call_tool(
                identity,
                config,
                name,
                arguments,
                expected_revision=expected_revision,
                before_call=before_call,
            )
        finally:
            self._invocation.reset(token)


@pytest.fixture
async def platform(tmp_path):
    store = PluginStore(tmp_path, encryption_key=base64.b64encode(b"s" * 32).decode())
    platform = PluginPlatform(
        store, SyntheticManager(), allowed_http_hosts=("example.test",)
    )
    yield platform
    await platform.close()


def install(
    platform,
    *,
    actor="alice",
    package="example.records",
    scope="personal",
    credentials=None,
    tool_policy=None,
):
    connector = ConnectorSpec(
        id="api", transport="http", url=f"https://example.test/{package}"
    )
    installation = platform.store.install_manifest(
        actor,
        PluginManifest(
            package_id=package, name=package, version="1", connectors=(connector,)
        ),
        scope_id=scope,
    )
    connection = platform.store.configure_connection(
        actor,
        connector,
        credentials=credentials,
        tool_policy=tool_policy,
        installation_id=installation.id,
        expected_installation_generation=installation.generation,
    )
    installation = platform.store.get_installation(actor, installation.id)
    return installation, connection


def buffered(_platform, registry, tool, *, actor="alice", call_id="call-1"):
    snapshot = compile_tool_execution_snapshot(registry, ToolPoolRequest(mode="chat"))
    arguments = {"query": "report"}
    decision = build_default_tool_policy_engine().evaluate(
        ToolPermissionContext(
            tool_name=tool.name,
            tool_def=tool,
            arguments=arguments,
            request_ctx=snapshot.request,
            actor_id=actor,
            session_id="chat-1",
            call_id=call_id,
        )
    )
    handlers = build_runtime_tool_handlers(
        registry=registry,
        custom_tool_handlers=registry.handlers,
        tool_defs=registry.tool_defs,
        attribution_run=AttributionRun.open(run_id="run-1", session_id="chat-1"),
        intent_actor_id=actor,
        intent_user_id=actor,
        intent_session_id="chat-1",
        tool_snapshot_id=snapshot.snapshot_id,
    )
    return BufferedToolCall(
        index=0,
        call_id=call_id,
        wire_tool_name=tool.name,
        effective_tool_name=tool.name,
        tool_ref=tool.tool_ref,
        arguments=arguments,
        tool_def=tool,
        handler=handlers[tool.name],
        permission=decision,
        resource_claims=tool.resolve_resource_claims(arguments),
    )


async def execute(call):
    return await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
        (call,), session_id="chat-1"
    )


@pytest.mark.asyncio
async def test_installed_metadata_is_offline_and_same_names_and_accounts_coexist(
    platform,
):
    first, _ = install(platform)
    second, _ = install(platform, scope="workspace-1")
    third, _ = install(platform, package="example.other")
    base = ToolRegistry(())
    assert await platform.extend_registry(base, "alice", scope_id="workspace-1") is base
    assert platform.manager.discoveries == []
    for item in (first, second, third):
        await platform.refresh("alice", item.id)
    registry = await platform.extend_registry(base, "alice", scope_id="workspace-1")
    assert len(registry.tool_defs) == 3
    assert len({tool.name for tool in registry.tool_defs}) == 3
    assert len({tool.tool_ref for tool in registry.tool_defs}) == 3
    assert all(
        len(tool.name) <= 64 and "." not in tool.name for tool in registry.tool_defs
    )
    assert await platform.extend_registry(base, "bob") is base
    assert (
        await platform.extend_registry(base, "alice", scope_id="workspace-1")
        is registry
    )

    # Reconstructing the process reads persisted metadata, never starts servers.
    restarted = PluginPlatform(
        platform.store, SyntheticManager(), allowed_http_hosts=("example.test",)
    )
    restored = await restarted.extend_registry(base, "alice", scope_id="workspace-1")
    assert {tool.tool_ref for tool in restored.tool_defs} == {
        tool.tool_ref for tool in registry.tool_defs
    }
    assert restarted.manager.discoveries == []
    assert restarted.manager.invocations == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "revoke",
    ["disable", "disable_reenable", "disconnect", "replace_account", "uninstall"],
)
async def test_old_approval_cannot_execute_after_binding_revocation(platform, revoke):
    installation, connection = install(platform)
    await platform.refresh("alice", installation.id)
    registry = await platform.extend_registry(ToolRegistry(()), "alice")
    call = buffered(platform, registry, registry.tool_defs[0])
    # Remote readOnlyHint never grants permission by itself.
    assert call.permission.decision == "ask"
    pending = await execute(call)
    assert pending.pending_permission_requests
    assert platform.manager.invocations == []

    if revoke in {"disable", "disable_reenable"}:
        installation = platform.store.set_enabled(
            "alice",
            installation.id,
            False,
            expected_generation=installation.generation,
        )
        if revoke == "disable_reenable":
            platform.store.set_enabled(
                "alice",
                installation.id,
                True,
                expected_generation=installation.generation,
            )
            current = await platform.extend_registry(ToolRegistry(()), "alice")
            assert current.tool_defs[0].name == call.effective_tool_name
            assert current.tool_defs[0].tool_ref != call.tool_ref
    elif revoke == "disconnect":
        await platform.disconnect(
            "alice", connection.id, expected_revision=connection.revision
        )
    elif revoke == "replace_account":
        connector = platform.store.get_revision(
            installation.revision_id
        ).manifest.connectors[0]
        platform.store.configure_connection(
            "alice",
            connector,
            connection_id=connection.id,
            expected_revision=connection.revision,
            account_label="Second account",
        )
    else:
        platform.store.uninstall(
            "alice", installation.id, expected_generation=installation.generation
        )

    resumed = _call_with_resolution(
        call,
        resolution=ToolPermissionResolution(approved=True),
        actor_id="alice",
        session_id="chat-1",
    )
    result = await execute(resumed)
    outcomes = [
        event.outcome
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    ]
    assert len(outcomes) == 1
    assert outcomes[0].kind is ToolOutcomeKind.BLOCKED
    assert platform.manager.invocations == []


@pytest.mark.asyncio
@pytest.mark.parametrize("revoke", ["disable", "replace_account"])
async def test_binding_revoked_while_awaiting_transport_cannot_execute(
    platform, revoke
):
    remote_calls = []

    class Session:
        async def initialize(self):
            return None

        async def list_tools(self, cursor=None):
            assert cursor is None
            return ListToolsResult(
                tools=[
                    Tool(
                        name="issues.search",
                        inputSchema={
                            "type": "object",
                            "properties": {"query": {"type": "string"}},
                            "required": ["query"],
                            "additionalProperties": False,
                        },
                    )
                ]
            )

        async def call_tool(self, name, arguments):
            remote_calls.append((name, arguments))
            return CallToolResult(content=[TextContent(type="text", text="done")])

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        yield Session()

    platform.manager = McpConnectionManager(
        session_factory=factory,
        per_connection_concurrency=1,
    )
    execution = None
    try:
        installation, connection = install(platform)
        await platform.refresh("alice", installation.id)
        registry = await platform.extend_registry(ToolRegistry(()), "alice")
        call = buffered(platform, registry, registry.tool_defs[0])
        approved = _call_with_resolution(
            call,
            resolution=ToolPermissionResolution(approved=True),
            actor_id="alice",
            session_id="chat-1",
        )
        identity = ConnectionIdentity(
            "alice",
            connection.id,
            connection.revision,
            connection.revision,
            "chat-1",
        )
        config = platform._config("alice", connection)
        await platform.manager.discover(identity, config)
        async with platform.manager._lease(identity, config):
            execution = asyncio.create_task(execute(approved))
            async with asyncio.timeout(1):
                while platform.manager._entries[identity].users != 2:
                    await asyncio.sleep(0)
            if revoke == "disable":
                platform.store.set_enabled(
                    "alice",
                    installation.id,
                    False,
                    expected_generation=installation.generation,
                )
            else:
                connector = platform.store.get_revision(
                    installation.revision_id
                ).manifest.connectors[0]
                platform.store.configure_connection(
                    "alice",
                    connector,
                    connection_id=connection.id,
                    expected_revision=connection.revision,
                    account_label="Replacement",
                )
        result = await asyncio.wait_for(execution, 1)
        outcomes = [
            event.outcome
            for event in result.events
            if isinstance(event, SchedulerToolResult)
        ]
        assert remote_calls == []
        assert len(outcomes) == 1 and outcomes[0].kind is ToolOutcomeKind.BLOCKED
    finally:
        if execution is not None:
            await asyncio.gather(execution, return_exceptions=True)
        await platform.close()


@pytest.mark.asyncio
async def test_approved_tool_uses_runtime_identity_and_secret_stays_out_of_declarations(
    platform,
):
    secret = "synthetic-private-bearer"
    installation, connection = install(platform, credentials={"bearer_token": secret})
    await platform.refresh("alice", installation.id)
    registry = await platform.extend_registry(ToolRegistry(()), "alice")
    tool = registry.tool_defs[0]
    snapshot = compile_tool_execution_snapshot(registry)
    rendered = json.dumps(snapshot.provider_tools([tool.tool_ref]))
    assert secret not in rendered
    assert secret not in str(tool.contract_digest)
    assert all(
        secret.encode() not in path.read_bytes()
        for path in platform.store.root.rglob("*.json")
    )
    call = buffered(platform, registry, tool)
    approved = _call_with_resolution(
        call,
        resolution=ToolPermissionResolution(approved=True),
        actor_id="alice",
        session_id="chat-1",
    )
    result = await execute(approved)
    outcomes = [
        event.outcome
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    ]
    assert len(outcomes) == 1 and outcomes[0].kind is ToolOutcomeKind.SUCCEEDED
    assert len(platform.manager.invocations) == 1
    identity, config, name, arguments, _revision = platform.manager.invocations[0]
    assert identity.actor_id == "alice" and identity.session_scope == "chat-1"
    assert identity.connection_id == connection.id
    assert config.headers["Authorization"] == "Bearer " + secret
    assert name == "issues.search" and arguments == {"query": "report"}


@pytest.mark.asyncio
async def test_same_package_keeps_actor_credentials_and_execution_isolated(platform):
    alice, alice_connection = install(
        platform, credentials={"bearer_token": "alice-private-token"}
    )
    bob, bob_connection = install(
        platform, actor="bob", credentials={"bearer_token": "bob-private-token"}
    )
    await platform.refresh("alice", alice.id)
    await platform.refresh("bob", bob.id)
    alice_registry = await platform.extend_registry(ToolRegistry(()), "alice")
    bob_registry = await platform.extend_registry(ToolRegistry(()), "bob")
    alice_tool = alice_registry.tool_defs[0]
    bob_tool = bob_registry.tool_defs[0]
    assert alice_tool.tool_ref != bob_tool.tool_ref
    crossed = buffered(platform, alice_registry, alice_tool, actor="bob")
    assert crossed.permission.decision == "deny"
    denied = await execute(crossed)
    assert any(
        event.outcome.kind is ToolOutcomeKind.BLOCKED
        for event in denied.events
        if isinstance(event, SchedulerToolResult)
    )
    assert not platform.manager.invocations

    for actor, registry, tool, connection in (
        ("alice", alice_registry, alice_tool, alice_connection),
        ("bob", bob_registry, bob_tool, bob_connection),
    ):
        call = buffered(platform, registry, tool, actor=actor)
        approved = _call_with_resolution(
            call,
            resolution=ToolPermissionResolution(approved=True),
            actor_id=actor,
            session_id="chat-1",
        )
        result = await execute(approved)
        assert any(
            event.outcome.kind is ToolOutcomeKind.SUCCEEDED
            for event in result.events
            if isinstance(event, SchedulerToolResult)
        )
        identity, config, *_ = platform.manager.invocations[-1]
        assert identity.actor_id == actor
        assert identity.connection_id == connection.id
        assert config.headers["Authorization"] == f"Bearer {actor}-private-token"


@pytest.mark.asyncio
async def test_effective_tool_policy_filters_catalog_and_revokes_old_call(platform):
    installation, connection = install(
        platform,
        tool_policy=CapabilityPolicy(
            enabled_tools=("issues.search",),
            tool_approval_modes={"issues.search": "approve"},
        ),
    )
    platform.manager.remote_tools[connection.url] = tuple(
        Tool(
            name=name,
            inputSchema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        )
        for name in ("issues.search", "issues.delete")
    )
    await platform.refresh("alice", installation.id)
    registry = await platform.extend_registry(ToolRegistry(()), "alice")
    assert len(registry.tool_defs) == 1
    allowed = buffered(platform, registry, registry.tool_defs[0])
    assert allowed.permission.decision == "allow"
    result = await execute(allowed)
    assert any(
        event.outcome.kind is ToolOutcomeKind.SUCCEEDED
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    )
    assert platform.manager.invocations[0][2] == "issues.search"

    connector = platform.store.get_revision(
        installation.revision_id
    ).manifest.connectors[0]
    platform.store.configure_connection(
        "alice",
        connector,
        connection_id=connection.id,
        expected_revision=connection.revision,
        tool_policy=CapabilityPolicy(disabled_tools=("issues.search", "issues.delete")),
    )
    await platform.refresh("alice", installation.id)
    assert not (await platform.extend_registry(ToolRegistry(()), "alice")).tool_defs
    blocked = await execute(allowed)
    assert any(
        event.outcome.kind is ToolOutcomeKind.BLOCKED
        for event in blocked.events
        if isinstance(event, SchedulerToolResult)
    )
    assert len(platform.manager.invocations) == 1


@pytest.mark.asyncio
async def test_bad_external_schema_is_isolated_from_other_installations(platform):
    valid, _ = install(platform)
    invalid, invalid_connection = install(platform, package="example.invalid")
    platform.manager.remote_tools[invalid_connection.url] = (
        Tool(
            name="unsafe",
            inputSchema={"type": "object", "$ref": "https://example.test/schema"},
        ),
    )
    await platform.refresh("alice", valid.id)
    with pytest.raises(PluginPlatformError, match="plugin_external_schema_reference"):
        await platform.refresh("alice", invalid.id)
    failed = platform.store.get_connection("alice", invalid_connection.id)
    assert failed.status == "error"
    assert failed.error_code == "plugin_external_schema_reference"
    assert not platform.store.catalog_path("alice", failed).exists()
    registry = await platform.extend_registry(ToolRegistry(()), "alice")
    assert len(registry.tool_defs) == 1
    assert registry.tool_defs[0].catalog.namespace == valid.id
    assert platform.manager.invocations == []

    # Persisted metadata is admitted through the same schema contract at restart.
    rejected_catalog = platform.manager.latest_catalog(
        "alice", failed.id, failed.revision
    )
    assert rejected_catalog is not None
    platform.store.save_catalog(
        "alice", failed, json.dumps(rejected_catalog.to_payload()).encode()
    )
    restarted = PluginPlatform(
        platform.store, SyntheticManager(), allowed_http_hosts=("example.test",)
    )
    restored = await restarted.extend_registry(ToolRegistry(()), "alice")
    assert len(restored.tool_defs) == 1
    assert restored.tool_defs[0].catalog.namespace == valid.id
    assert restarted.manager.discoveries == []


@pytest.mark.asyncio
async def test_hosted_discovery_rejects_unapproved_egress_before_transport(tmp_path):
    manager = SyntheticManager()
    platform = PluginPlatform(PluginStore(tmp_path), manager)
    installation, _ = install(platform)
    with pytest.raises(
        PluginPlatformError, match="plugin_http_destination_not_allowed"
    ):
        await platform.refresh("alice", installation.id)
    assert manager.discoveries == []


def test_package_skill_overlay_pins_files_and_rejects_old_installation_revision(
    platform,
):
    from vestry.runtime.skills.registry import SkillRegistry

    manifest = PluginManifest(
        package_id="example.skills",
        name="Portable skills",
        version="1",
        skills=(SkillComponent(id="search", path="skills/search/SKILL.md"),),
    )
    files = {
        "skills/search/SKILL.md": (
            b"---\nname: search\ndescription: Search records\n---\n"
            b"Read workflow.md before using records.\n"
        ),
        "skills/search/workflow.md": b"Original approved workflow",
    }
    revision = platform.store.packages.prepare(manifest, files=files)
    installation = platform.store.install_revision("alice", revision.revision_id)
    base = SkillRegistry({})
    original = platform.skill_registry("alice", base)
    skill_id = f"plugin:{installation.id}:search"
    assert (
        original.load_source_file_markdown(skill_id, "workflow.md")
        == "Original approved workflow"
    )
    assert platform.skill_registry("bob", base).get(skill_id) is None

    companion = (
        platform.store.package_path(revision.revision_id) / "skills/search/workflow.md"
    )
    companion.write_text("Changed after activation")
    assert original.load_source_file_markdown(skill_id, "workflow.md") is None

    updated = platform.store.packages.prepare(
        manifest.model_copy(update={"version": "2"}),
        files={**files, "skills/search/workflow.md": b"Updated approved workflow"},
    )
    platform.store.install_revision("alice", updated.revision_id)
    assert original.load_body(skill_id) is None
    current = platform.skill_registry("alice", base)
    assert current.get(skill_id).version == updated.revision_id
    assert (
        current.load_source_file_markdown(skill_id, "workflow.md")
        == "Updated approved workflow"
    )


@pytest.mark.asyncio
async def test_detached_batch_installs_actor_skill_scope_for_current_and_deferred_tools(
    platform,
    monkeypatch,
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
    from vestry.orchestrator.tool_policy import (
        InMemoryToolPermissionStore,
        PendingToolInvocation,
        PendingToolPermission,
    )
    from vestry.orchestrator.tool_pool import tool_pool_request_payload
    from vestry.runtime.contracts import ToolResultEvent
    from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
    from vestry.runtime.loop_state import ResponsesLoopState
    from vestry.runtime.skills.context import get_skill_invocation_context
    from vestry.runtime.skills.skill_tool import skill_tool_handler
    from vestry.runtime.turn_coordinator import TurnCoordinator

    revision = platform.store.packages.prepare(
        PluginManifest(
            package_id="example.detached",
            name="Detached skill",
            version="1",
            skills=(SkillComponent(id="search", path="skills/search/SKILL.md"),),
        ),
        files={
            "skills/search/SKILL.md": (
                b"---\nname: search\ndescription: Search records\n---\n"
                b"Actor-owned detached workflow.\n"
            ),
        },
    )
    installation = platform.store.install_revision(
        "alice",
        revision.revision_id,
        scope_id="workspace-1",
    )
    skill_id = f"plugin:{installation.id}:search"
    loaded = []

    async def load_skill(_arguments):
        context = get_skill_invocation_context()
        result = await skill_tool_handler({"skill": skill_id, "args": "reload"})
        loaded.append((context.actor if context else None, result))
        return result

    tool = ToolDef(
        name="load_plugin_skill",
        input_schema={
            "type": "object",
            "properties": {"phase": {"type": "string"}},
            "required": ["phase"],
            "additionalProperties": False,
        },
        handler=load_skill,
        description_builder="Load the installed plugin skill.",
        display=ToolDisplaySpec(capability_kind="read"),
    )
    snapshot = compile_tool_execution_snapshot(
        ToolRegistry((tool,)),
        ToolPoolRequest(provider="openai", mode="chat"),
    )
    pending = PendingToolPermission(
        session_id="chat-1",
        actor="alice",
        call_id="current",
        wire_tool_name=tool.name,
        effective_tool_name=tool.name,
        tool_ref=tool.tool_ref,
        tool_snapshot_id=snapshot.snapshot_id,
        tool_pool_request=tool_pool_request_payload(snapshot.request),
        arguments={"phase": "current"},
        previous_response_id="previous",
        provider="openai",
        provider_model=None,
        original_query="Continue the workflow",
        run_id="run-1",
        loop_state=ResponsesLoopState.create(),
        attribution_snapshot=AttributionRun.open(
            run_id="run-1",
            session_id="chat-1",
        )
        .freeze()
        .model_dump(mode="json"),
        deferred_calls=(
            PendingToolInvocation(
                index=1,
                call_id="deferred",
                wire_tool_name=tool.name,
                effective_tool_name=tool.name,
                tool_ref=tool.tool_ref,
                arguments={"phase": "deferred"},
            ),
        ),
        runtime_metadata={
            "turn_resume_schema_version": 2,
            "timezone": "UTC",
            "business_date": "2026-11-15",
            "active_ledger_id": "workspace-1",
            "tool_runtime_state": {},
            "pending_tool_contracts": {tool.tool_ref: tool.contract_digest},
        },
    )
    monkeypatch.setattr(
        "vestry.plugins.platform.runtime.get_plugin_platform", lambda: platform
    )
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    coordinator = TurnCoordinator(
        loop=SimpleNamespace(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        tool_permission_store=InMemoryToolPermissionStore(),
        tool_registry_factory=lambda _request: snapshot,
        intent_checkpoint_store=NullDurableIntentCheckpointStore(),
    )
    coordinator._permission_session = SimpleNamespace(
        get_or_restore_pending=AsyncMock(return_value=pending),
        claimed_lease_id=lambda **_kwargs: "lease-1",
        claimed_resolution=lambda **_kwargs: None,
    )
    stream = coordinator.resolve_tool_permission_stream(
        session_id="chat-1",
        call_id="current",
        approved=True,
        actor="alice",
        _intent_lease_id="lease-1",
        _intent_frontier_index=7,
    )
    results = []
    try:
        # The first event owns the outer preference scopes. Later advances can
        # occur in another task without leaking the skill scope into consumers.
        await anext(stream)
        assert get_skill_invocation_context() is None
        while len(results) < 2:
            event = await asyncio.wait_for(asyncio.create_task(anext(stream)), 1)
            if isinstance(event, ToolResultEvent):
                results.append(event)
            assert get_skill_invocation_context() is None
    finally:
        await stream.aclose()
    assert len(loaded) == 2
    assert all(actor == "alice" for actor, _result in loaded)
    assert all(
        "Actor-owned detached workflow." in result.get("protocol_markdown", "")
        for _actor, result in loaded
    )
    assert all(result.status != "error" for result in results)
