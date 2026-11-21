"""Failure and identity boundaries for the shared MCP transport owner."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from vestry.plugins.platform.models import PluginPlatformError
from vestry.plugins.platform.transport import (
    ConnectionIdentity,
    McpConnectionManager,
    TransportConfig,
)


class RemoteSession:
    def __init__(self):
        self.tools = [
            Tool(
                name="search",
                description="Find records",
                inputSchema={"type": "object", "properties": {}},
            )
        ]
        self.calls: list[tuple[str, dict]] = []
        self.catalog_reads = 0

    async def initialize(self):
        return None

    async def list_tools(self, cursor=None):
        assert cursor is None
        self.catalog_reads += 1
        return ListToolsResult(tools=self.tools)

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return CallToolResult(content=[TextContent(type="text", text="done")])


def identity(actor="alice", session="chat-1"):
    return ConnectionIdentity(actor, "connection-1", 1, 1, session)


def config(**kwargs):
    return TransportConfig(transport="stdio", command="synthetic", **kwargs)


@pytest.mark.asyncio
async def test_catalog_and_private_sessions_are_isolated_by_actor_and_chat():
    opened: list[RemoteSession] = []
    closed: list[RemoteSession] = []

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        session = RemoteSession()
        opened.append(session)
        try:
            yield session
        finally:
            closed.append(session)

    manager = McpConnectionManager(session_factory=factory, max_connections=3)
    try:
        alice = await manager.discover(identity(), config())
        assert await manager.discover(identity(), config()) is alice
        await manager.discover(identity("bob"), config())
        await manager.discover(identity(session="chat-2"), config())
        assert len(opened) == 3
        assert sum(session.catalog_reads for session in opened) == 3
        await manager.invalidate_connection("alice", "connection-1")
        assert manager.cached_catalog(identity()) is None
        assert manager.cached_catalog(identity(session="chat-2")) is None
        assert manager.cached_catalog(identity("bob")) is not None
        assert manager.live_connections == 1
    finally:
        await manager.close()
    assert len(closed) == len(opened)


@pytest.mark.asyncio
async def test_tool_list_change_invalidates_old_contract_before_remote_call():
    session = RemoteSession()
    notifications = []

    @asynccontextmanager
    async def factory(_config, changed, **_options):
        notifications.append(changed)
        yield session

    manager = McpConnectionManager(session_factory=factory)
    try:
        original = await manager.discover(identity(), config())
        session.tools = [
            session.tools[0].model_copy(update={"description": "Changed contract"})
        ]
        notifications[0]()
        with pytest.raises(PluginPlatformError, match="plugin_toolset_changed"):
            await manager.call_tool(
                identity(), config(), "search", {}, expected_revision=original.revision
            )
        assert session.calls == []
        assert session.catalog_reads == 2
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_shutdown_tracks_evicted_owner_until_its_transport_exits():
    """An idle eviction must not orphan the task owning an SDK cancel scope."""
    closing_started = asyncio.Event()
    allow_exit = asyncio.Event()
    started = 0

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        nonlocal started
        started += 1
        try:
            yield RemoteSession()
        finally:
            closing_started.set()
            await allow_exit.wait()

    manager = McpConnectionManager(session_factory=factory, max_connections=1)
    old_owner = None
    close_task = None
    try:
        await manager.discover(identity(), config())
        old_owner = manager._entries[identity()].task
        # A second session evicts the idle first owner, whose SDK cleanup is slow.
        with pytest.raises(PluginPlatformError, match="plugin_discovery_timeout"):
            await manager.discover(
                identity(session="chat-2"), config(discovery_timeout_seconds=0.03)
            )
        await asyncio.wait_for(closing_started.wait(), 1)
        await manager.invalidate_connection("alice", "connection-1")
        close_task = asyncio.create_task(manager.close())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not close_task.done() or (old_owner is not None and old_owner.done())
        allow_exit.set()
        await asyncio.wait_for(close_task, 1)
        assert old_owner is not None and old_owner.done()
    finally:
        allow_exit.set()
        if old_owner is not None and not old_owner.done():
            old_owner.cancel()
            await asyncio.gather(old_owner, return_exceptions=True)
        if close_task is not None:
            await asyncio.gather(close_task, return_exceptions=True)
        await manager.close()


@pytest.mark.asyncio
async def test_reconnect_confirms_live_toolset_before_using_persisted_metadata():
    sessions = []

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        session = RemoteSession()
        if len(sessions) >= 2:
            session.tools = [
                session.tools[0].model_copy(
                    update={"description": "New server version"}
                )
            ]
        sessions.append(session)
        yield session

    manager = McpConnectionManager(session_factory=factory, max_connections=1)
    try:
        original = await manager.discover(identity(), config())
        await manager.discover(identity(session="other-chat"), config())
        assert manager.cached_catalog(identity()) is original
        with pytest.raises(PluginPlatformError, match="plugin_toolset_changed"):
            await manager.call_tool(
                identity(), config(), "search", {}, expected_revision=original.revision
            )
        assert len(sessions) == 3
        assert sessions[-1].catalog_reads == 1
        assert not any(session.calls for session in sessions)
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_busy_actor_has_bounded_queue_without_blocking_other_actor():
    entered = asyncio.Event()
    finish = asyncio.Event()
    calls = []

    class SlowSession(RemoteSession):
        async def call_tool(self, name, arguments):
            assert name == "search"
            calls.append(arguments)
            if arguments.get("wait"):
                entered.set()
                await finish.wait()
            return CallToolResult(content=[TextContent(type="text", text="done")])

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        yield SlowSession()

    manager = McpConnectionManager(
        session_factory=factory,
        max_connections=2,
        max_connections_per_actor=1,
        max_pending_per_connection=1,
        per_connection_concurrency=1,
    )
    first = None
    try:
        alice = await manager.discover(identity(), config())
        first = asyncio.create_task(
            manager.call_tool(
                identity(),
                config(),
                "search",
                {"wait": True},
                expected_revision=alice.revision,
            )
        )
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(PluginPlatformError, match="plugin_connection_queue_full"):
            await manager.call_tool(
                identity(), config(), "search", {}, expected_revision=alice.revision
            )
        with pytest.raises(PluginPlatformError, match="plugin_connection_queue_full"):
            await manager.discover(identity(session="other-chat"), config())
        with pytest.raises(PluginPlatformError, match="plugin_connection_capacity"):
            await manager.discover(
                ConnectionIdentity("alice", "connection-2", 1, 1, "other-chat"),
                config(),
            )
        bob = await manager.discover(identity("bob"), config())
        await manager.call_tool(
            identity("bob"), config(), "search", {}, expected_revision=bob.revision
        )
        assert calls == [{"wait": True}, {}]
    finally:
        finish.set()
        if first is not None:
            await asyncio.gather(first, return_exceptions=True)
        await manager.close()


@pytest.mark.asyncio
async def test_private_chats_share_connection_execution_concurrency():
    entered = asyncio.Event()
    finish = asyncio.Event()
    started = []
    sessions = []
    active = 0
    peak_active = 0

    class SlowSession(RemoteSession):
        async def call_tool(self, name, arguments):
            nonlocal active, peak_active
            assert name == "search"
            started.append(arguments["chat"])
            active += 1
            peak_active = max(peak_active, active)
            entered.set()
            try:
                await finish.wait()
                return CallToolResult(content=[TextContent(type="text", text="done")])
            finally:
                active -= 1

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        session = SlowSession()
        sessions.append(session)
        yield session

    manager = McpConnectionManager(
        session_factory=factory,
        max_connections=2,
        max_connections_per_actor=2,
        max_pending_per_connection=2,
        per_connection_concurrency=1,
    )
    calls = []
    try:
        first_identity = identity()
        second_identity = identity(session="chat-2")
        first_catalog = await manager.discover(first_identity, config())
        second_catalog = await manager.discover(second_identity, config())
        assert len(sessions) == 2
        calls.append(
            asyncio.create_task(
                manager.call_tool(
                    first_identity,
                    config(),
                    "search",
                    {"chat": "first"},
                    expected_revision=first_catalog.revision,
                )
            )
        )
        await asyncio.wait_for(entered.wait(), 1)
        calls.append(
            asyncio.create_task(
                manager.call_tool(
                    second_identity,
                    config(),
                    "search",
                    {"chat": "second"},
                    expected_revision=second_catalog.revision,
                )
            )
        )
        async with asyncio.timeout(1):
            while sum(entry.users for entry in manager._entries.values()) != 2:
                await asyncio.sleep(0)
        assert started == ["first"]
        finish.set()
        await asyncio.wait_for(asyncio.gather(*calls), 1)
        assert started == ["first", "second"]
        assert peak_active == 1
    finally:
        finish.set()
        await asyncio.gather(*calls, return_exceptions=True)
        await manager.close()


@pytest.mark.asyncio
async def test_failed_session_identities_do_not_accumulate_unbounded_metadata():
    @asynccontextmanager
    async def broken_factory(_config, _changed, **_options):
        raise RuntimeError("synthetic startup failure")
        yield  # pragma: no cover - retain an async context-manager generator

    manager = McpConnectionManager(session_factory=broken_factory, max_catalogs=3)
    try:
        for index in range(12):
            with pytest.raises(PluginPlatformError, match="plugin_connection_failed"):
                await manager.discover(
                    ConnectionIdentity("alice", f"failed-{index}", 1, 1, "chat-1"),
                    config(),
                )
        # Owner/discovery completion callbacks remove ephemeral invalidations.
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert manager.live_connections == 0
        assert len(manager._backoff) <= 3
        assert not manager._catalog_tasks
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_startup_backoff_is_shared_across_chats_and_scoped_to_credentials():
    starts = 0

    @asynccontextmanager
    async def broken_factory(_config, _changed, **_options):
        nonlocal starts
        starts += 1
        raise RuntimeError("synthetic startup failure")
        yield  # pragma: no cover - retain an async context-manager generator

    manager = McpConnectionManager(session_factory=broken_factory)
    try:
        with pytest.raises(PluginPlatformError, match="plugin_connection_failed"):
            await manager.discover(identity(), config())
        with pytest.raises(PluginPlatformError, match="plugin_connection_backoff"):
            await manager.discover(identity(session="new-chat"), config())
        assert starts == 1

        with pytest.raises(PluginPlatformError, match="plugin_connection_failed"):
            await manager.discover(identity("bob"), config())
        with pytest.raises(PluginPlatformError, match="plugin_connection_failed"):
            await manager.discover(
                ConnectionIdentity("alice", "connection-1", 2, 1, "new-chat"),
                config(),
            )
        assert starts == 3

        await manager.invalidate_connection("alice", "connection-1")
        with pytest.raises(PluginPlatformError, match="plugin_connection_failed"):
            await manager.discover(identity(), config())
        assert starts == 4
        with pytest.raises(PluginPlatformError, match="plugin_connection_backoff"):
            await manager.discover(identity("bob", session="new-chat"), config())
        assert starts == 4
    finally:
        await manager.close()
