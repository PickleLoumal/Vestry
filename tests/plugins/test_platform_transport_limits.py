"""Streaming limits and catalog publication at the physical dispatch boundary."""

from __future__ import annotations

import asyncio
import gzip
import json
import sys
import zlib
from contextlib import asynccontextmanager

import httpx
import pytest
from httpx_sse import EventSource
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import (
    CallToolResult,
    Implementation,
    InitializeResult,
    ListToolsResult,
    ServerCapabilities,
    TextContent,
    Tool,
)

from vestry.plugins.platform.models import PluginPlatformError
from vestry.plugins.platform.transport import (
    ConnectionIdentity,
    McpConnectionManager,
    ToolCatalog,
    TransportConfig,
)
from vestry.plugins.platform.wire import BoundedHttpTransport, IngressLimits


def identity(actor="alice", chat="chat"):
    return ConnectionIdentity(actor, "account", 1, 1, chat)


CONFIG = TransportConfig("stdio", command="synthetic")


def tool(description="original"):
    return Tool(name="search", description=description, inputSchema={"type": "object"})


class Session:
    def __init__(self):
        self.tools = [tool()]
        self.calls = []

    async def initialize(self):
        return None

    async def list_tools(self, cursor=None):
        assert cursor is None
        return ListToolsResult(tools=self.tools)

    async def call_tool(self, _name, arguments):
        self.calls.append(arguments)
        return CallToolResult(content=[TextContent(type="text", text="done")])


@pytest.mark.asyncio
async def test_list_changed_blocks_call_already_waiting_for_account_slot():
    entered = asyncio.Event()
    finish = asyncio.Event()
    notifications = []

    class BlockingSession(Session):
        async def call_tool(self, _name, arguments):
            self.calls.append(arguments)
            if arguments.get("hold"):
                entered.set()
                await finish.wait()
            return CallToolResult(content=[])

    session = BlockingSession()

    @asynccontextmanager
    async def factory(_config, changed, **_options):
        notifications.append(changed)
        yield session

    manager = McpConnectionManager(
        session_factory=factory, per_connection_concurrency=1
    )
    calls = []
    try:
        catalog = await manager.discover(identity(), CONFIG)
        calls.append(
            asyncio.create_task(
                manager.call_tool(
                    identity(),
                    CONFIG,
                    "search",
                    {"hold": True},
                    expected_revision=catalog.revision,
                )
            )
        )
        await entered.wait()
        calls.append(
            asyncio.create_task(
                manager.call_tool(
                    identity(), CONFIG, "search", {}, expected_revision=catalog.revision
                )
            )
        )
        async with asyncio.timeout(1):
            while manager._entries[identity()].users != 2:
                await asyncio.sleep(0)
        session.tools = [tool("changed")]
        notifications[0]()
        assert manager.cached_catalog(identity()) is None
        finish.set()
        await calls[0]
        with pytest.raises(PluginPlatformError, match="plugin_toolset_changed"):
            await calls[1]
        assert session.calls == [{"hold": True}]
        updated = await manager.discover(identity(), CONFIG)
        assert updated.revision != catalog.revision
    finally:
        finish.set()
        await asyncio.gather(*calls, return_exceptions=True)
        await manager.close()


@pytest.mark.asyncio
async def test_notifications_during_refresh_discard_stale_pages_until_stable():
    reading = asyncio.Event()
    finish = asyncio.Event()
    notifications = []

    class ChangingSession(Session):
        reads = 0

        async def list_tools(self, cursor=None):
            assert cursor is None
            self.reads += 1
            if self.reads == 2:
                reading.set()
                await finish.wait()
                return ListToolsResult(tools=[tool("stale response")])
            return ListToolsResult(tools=self.tools)

    session = ChangingSession()

    @asynccontextmanager
    async def factory(_config, changed, **_options):
        notifications.append(changed)
        yield session

    manager = McpConnectionManager(session_factory=factory)
    try:
        original = await manager.discover(identity(), CONFIG)
        revision = manager.actor_catalog_revision("alice")
        notifications[0]()
        await reading.wait()
        notifications[0]()
        notifications[0]()
        assert manager.cached_catalog(identity()) is None
        assert manager.actor_catalog_revision("alice") == revision
        session.tools = [tool("latest response")]
        finish.set()
        updated = await manager.discover(identity(), CONFIG)
        assert updated.tools[0].description == "latest response"
        assert updated.revision != original.revision
        assert session.reads == 3
        assert manager._entries[identity()].published_epoch == 3
    finally:
        finish.set()
        await manager.close()


@pytest.mark.asyncio
async def test_older_private_session_refresh_cannot_overwrite_newer_publication():
    reading = asyncio.Event()
    finish = asyncio.Event()
    opened = []

    class SlowSession(Session):
        reads = 0

        async def list_tools(self, cursor=None):
            assert cursor is None
            self.reads += 1
            if self.reads == 1:
                reading.set()
                await finish.wait()
                return ListToolsResult(tools=[tool()])
            return ListToolsResult(tools=[tool("new publication")])

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        session = SlowSession() if opened else Session()
        opened.append(session)
        yield session

    manager = McpConnectionManager(session_factory=factory)
    pending = None
    try:
        await manager.discover(identity(), CONFIG)
        pending = asyncio.create_task(manager.discover(identity(chat="other"), CONFIG))
        await reading.wait()
        opened[0].tools = [tool("new publication")]
        latest = await manager.discover(identity(), CONFIG, refresh=True)
        revision = manager.actor_catalog_revision("alice")
        finish.set()
        assert await pending is latest
        assert opened[1].reads == 2
        assert manager.actor_catalog_revision("alice") == revision
    finally:
        finish.set()
        if pending:
            await asyncio.gather(pending, return_exceptions=True)
        await manager.close()


@pytest.mark.asyncio
async def test_queue_timeout_does_not_report_a_remote_side_effect():
    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        yield Session()

    manager = McpConnectionManager(
        session_factory=factory, per_connection_concurrency=1
    )
    config = TransportConfig("stdio", command="synthetic", call_timeout_seconds=0.01)
    try:
        catalog = await manager.discover(identity(), config)
        async with manager._entries[identity()].semaphore:
            with pytest.raises(PluginPlatformError, match="plugin_dispatch_timeout"):
                await manager.call_tool(
                    identity(), config, "search", {}, expected_revision=catalog.revision
                )
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_shared_catalog_keeps_private_sessions_and_actor_revisions():
    opened = []

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        session = Session()
        opened.append(session)
        yield session

    manager = McpConnectionManager(session_factory=factory, max_catalogs=1)
    try:
        first = await manager.discover(identity(), CONFIG)
        alice_revision = manager.actor_catalog_revision("alice")
        second = await manager.discover(identity(chat="other"), CONFIG)
        assert second is first
        assert len(opened) == 2
        assert manager.actor_catalog_revision("alice") == alice_revision
        await manager.discover(identity("bob"), CONFIG)
        bob_revision = manager.actor_catalog_revision("bob")
        assert manager.cached_catalog(identity()) is None
        assert manager.actor_catalog_revision("alice") == alice_revision
        third = await manager.discover(identity(chat="third"), CONFIG)
        assert third.revision == first.revision
        assert manager.actor_catalog_revision("alice") == alice_revision
        assert manager.actor_catalog_revision("bob") == bob_revision
        opened[-1].tools = [tool("new content")]
        await manager.discover(identity(chat="third"), CONFIG, refresh=True)
        assert manager.actor_catalog_revision("alice") > alice_revision
        assert manager.actor_catalog_revision("bob") == bob_revision
        await manager.invalidate_connection("bob", "account")
        assert manager.actor_catalog_revision("bob") > bob_revision
    finally:
        await manager.close()


def test_catalog_byte_budget_and_fingerprint_watermark_are_bounded():
    catalog = ToolCatalog((tool("x" * 300),), "a" * 64)
    size = len(json.dumps(catalog.to_payload(), separators=(",", ":")).encode())
    manager = McpConnectionManager(
        max_catalogs=20, max_cached_catalog_bytes=size * 2, max_catalog_fingerprints=3
    )
    original_empty = manager.actor_catalog_revision("alice")
    manager.cache_catalog(identity(), CONFIG, catalog)
    first = manager.actor_catalog_revision("alice")
    for actor in ("bob", "carol"):
        manager.cache_catalog(identity(actor), CONFIG, catalog)
    assert manager._catalog_bytes == 2 * size
    assert len(manager._catalogs) == 2
    assert manager.actor_catalog_revision("alice") == first
    manager.cache_catalog(identity("dave"), CONFIG, catalog)
    assert len(manager._catalog_fingerprints) == 3
    assert len(manager._actor_revisions) == 3
    assert manager.actor_catalog_revision("alice") > first > original_empty
    assert manager.actor_catalog_revision("unseen") > original_empty


@pytest.mark.asyncio
async def test_disk_seed_cannot_restore_old_contract_after_live_catalog_eviction():
    session = Session()
    notifications = []

    @asynccontextmanager
    async def factory(_config, changed, **_options):
        notifications.append(changed)
        yield session

    manager = McpConnectionManager(session_factory=factory, max_catalogs=1)
    try:
        assert manager.known_catalog_revision(identity(), CONFIG) is None
        persisted = await manager.discover(identity(), CONFIG)
        session.tools = [tool("live update")]
        notifications[0]()
        latest = await manager.discover(identity(), CONFIG)
        revision = manager.actor_catalog_revision("alice")
        assert latest.revision != persisted.revision

        # A different account evicts the heavy catalog, leaving its known digest.
        assert manager.seed_catalog(identity("bob"), CONFIG, persisted) is persisted
        assert manager.latest_catalog("alice", "account", 1) is None
        assert (
            manager.known_catalog_revision(identity(chat="offline"), CONFIG)
            == latest.revision
        )
        assert (
            manager.known_catalog_revision(
                ConnectionIdentity("alice", "account", 2, 1, "offline"), CONFIG
            )
            is None
        )
        assert (
            manager.known_catalog_revision(
                identity(), TransportConfig("stdio", command="changed-config")
            )
            is None
        )
        assert manager.seed_catalog(identity(), CONFIG, persisted) is None
        assert manager.latest_catalog("alice", "account", 1) is None
        assert manager.actor_catalog_revision("alice") == revision

        assert manager.seed_catalog(identity(), CONFIG, latest) is latest
        assert manager.latest_catalog("alice", "account", 1) is latest
        assert manager.actor_catalog_revision("alice") == revision
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_initialize_metadata_is_bounded_and_round_trips_with_catalog():
    class MetadataSession(Session):
        async def initialize(self):
            return InitializeResult(
                protocolVersion="2025-11-25",
                serverInfo=Implementation(name="server", version="1"),
                instructions="说明" * 5000,
                capabilities=ServerCapabilities.model_validate(
                    {"tools": {}, "tasks": {"requests": {"tools": {"call": {}}}}}
                ),
            )

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        yield MetadataSession()

    manager = McpConnectionManager(session_factory=factory)
    try:
        catalog = await manager.discover(identity(), CONFIG)
        assert catalog.metadata.protocol_version == "2025-11-25"
        assert catalog.metadata.server_name == "server"
        assert catalog.metadata.supports_tasks
        assert 4090 <= len(catalog.metadata.instructions.encode()) <= 4096
        assert ToolCatalog.from_payload(catalog.to_payload()) == catalog
    finally:
        await manager.close()


class CountingStream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.consumed = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            self.consumed += len(chunk)
            yield chunk

    async def aclose(self):
        self.closed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["identity", "gzip"])
async def test_http_limit_counts_decompressed_bytes_before_json_parser(encoding):
    body = b'{"text":"' + b"x" * (1024 * 1024) + b'"}'
    encoded = gzip.compress(body) if encoding == "gzip" else body
    stream = CountingStream(
        [encoded[offset : offset + 128] for offset in range(0, len(encoded), 128)]
    )
    errors = []

    async def respond(_request):
        return httpx.Response(
            200,
            stream=stream,
            headers={"content-type": "application/json", "content-encoding": encoding},
        )

    transport = BoundedHttpTransport(
        IngressLimits(1024), errors.append, transport=httpx.MockTransport(respond)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(PluginPlatformError, match="plugin_message_limit"):
            await client.get("https://offline.invalid")
    assert [error.code for error in errors] == ["plugin_message_limit"]
    assert stream.consumed < len(encoded)
    assert stream.closed


@pytest.mark.asyncio
async def test_sse_budget_is_per_event_and_handles_split_crlf_boundaries():
    errors = []
    valid = b"data: " + b"x" * 60 + b"\r\n\r\n"
    invalid = b"data: " + b"x" * 200 + b"\n\n"
    data = valid * 10 + invalid
    stream = CountingStream([bytes([byte]) for byte in data])

    async def respond(_request):
        return httpx.Response(
            200, stream=stream, headers={"content-type": "text/event-stream"}
        )

    transport = BoundedHttpTransport(
        IngressLimits(100), errors.append, transport=httpx.MockTransport(respond)
    )
    received = bytearray()
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(PluginPlatformError, match="plugin_message_limit"):
            async with client.stream("GET", "https://offline.invalid") as response:
                async for chunk in response.aiter_bytes():
                    received.extend(chunk)
    assert received.startswith(valid * 10)
    assert stream.consumed < len(data)
    assert len(errors) == 1


@pytest.mark.asyncio
async def test_exact_sse_event_budget_does_not_carry_crlf_bytes_to_next_event():
    event = b"data: " + b"x" * 60 + b"\r\n\r\n"
    stream = CountingStream([bytes([byte]) for byte in event * 2])

    async def respond(_request):
        return httpx.Response(
            200, stream=stream, headers={"content-type": "text/event-stream"}
        )

    errors = []
    transport = BoundedHttpTransport(
        IngressLimits(len(event)), errors.append, transport=httpx.MockTransport(respond)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        response = await client.get("https://offline.invalid")
        assert response.content == event * 2
    assert not errors


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
@pytest.mark.parametrize("limit", [100, 273, 274])
async def test_compressed_sse_budget_preserves_crlf_across_empty_output(
    encoding, limit
):
    event = (b"data: " + b"x" * 60 + b"\r\n") * 4 + b"\r\n"
    compressor = zlib.compressobj(wbits=31 if encoding == "gzip" else zlib.MAX_WBITS)
    encoded = bytearray()
    for line in (event * 2).splitlines(keepends=True):
        # Flush between CR and LF so compressed chunks can decode to no bytes
        # while the SSE line ending is still pending.
        for part in (line[:-1], line[-1:]):
            encoded.extend(compressor.compress(part))
            encoded.extend(compressor.flush(zlib.Z_SYNC_FLUSH))
    encoded.extend(compressor.flush())
    stream = CountingStream([bytes([byte]) for byte in encoded])
    errors = []

    async def respond(_request):
        return httpx.Response(
            200,
            stream=stream,
            headers={"content-type": "text/event-stream", "content-encoding": encoding},
        )

    transport = BoundedHttpTransport(
        IngressLimits(limit), errors.append, transport=httpx.MockTransport(respond)
    )
    async with (
        httpx.AsyncClient(transport=transport) as client,
        client.stream("GET", "https://offline.invalid") as response,
    ):
        events = EventSource(response).aiter_sse()
        if limit < len(event):
            with pytest.raises(PluginPlatformError, match="plugin_message_limit"):
                await anext(events)
        else:
            expected = "\n".join(["x" * 60] * 4)
            assert [item.data async for item in events] == [expected] * 2
    assert stream.closed
    if limit < len(event):
        assert [error.code for error in errors] == ["plugin_message_limit"]
        assert stream.consumed < len(encoded)
    else:
        assert not errors


@pytest.mark.asyncio
async def test_real_sdk_rejects_oversize_result_and_closes_only_its_owner():
    body_streams = []
    sessions = []

    async def respond(request):
        if request.method != "POST":
            return httpx.Response(405)
        payload = json.loads(request.content)
        if "id" not in payload:
            return httpx.Response(202)
        if payload["method"] == "initialize":
            result = {
                "protocolVersion": payload["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bounded-server", "version": "1"},
            }
        elif payload["method"] == "tools/list":
            result = {"tools": [{"name": "search", "inputSchema": {"type": "object"}}]}
        else:
            result = {
                "content": [
                    {
                        "type": "text",
                        "text": "x" * (65536 if request.url.path == "/alice" else 1),
                    }
                ]
            }
        body = json.dumps(
            {"jsonrpc": "2.0", "id": payload["id"], "result": result}
        ).encode()
        stream = CountingStream(
            [body[offset : offset + 512] for offset in range(0, len(body), 512)]
        )
        if payload["method"] == "tools/call":
            body_streams.append(stream)
        return httpx.Response(
            200, stream=stream, headers={"content-type": "application/json"}
        )

    @asynccontextmanager
    async def factory(config, _changed, *, limits, on_error):
        async def messages(message):
            if isinstance(message, Exception):
                raise message

        transport = BoundedHttpTransport(
            limits, on_error, transport=httpx.MockTransport(respond)
        )
        async with (
            httpx.AsyncClient(transport=transport) as client,
            streamable_http_client(config.url, http_client=client) as streams,
            ClientSession(streams[0], streams[1], message_handler=messages) as session,
        ):
            sessions.append(session)
            yield session

    manager = McpConnectionManager(session_factory=factory, max_result_bytes=1024)
    alice = TransportConfig("http", url="https://offline.invalid/alice")
    bob = TransportConfig("http", url="https://offline.invalid/bob")
    try:
        alice_catalog = await manager.discover(identity(), alice)
        bob_catalog = await manager.discover(identity("bob"), bob)
        with pytest.raises(PluginPlatformError, match="plugin_call_outcome_unknown"):
            async with asyncio.timeout(2):
                await manager.call_tool(
                    identity(),
                    alice,
                    "search",
                    {},
                    expected_revision=alice_catalog.revision,
                )
        assert body_streams[0].consumed == 1536
        assert body_streams[0].closed
        result = await manager.call_tool(
            identity("bob"), bob, "search", {}, expected_revision=bob_catalog.revision
        )
        assert result.content[0].text == "x"
        assert len(sessions) == 2
        assert manager._entries[identity("bob")].error is None
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_stdio_rejects_oversize_unterminated_frame_before_json_parse(tmp_path):
    server = tmp_path / "oversize.py"
    server.write_text(
        "import sys\nsys.stdin.readline()\n"
        "sys.stdout.write('x' * 65536)\nsys.stdout.flush()\nsys.stdin.read()\n"
    )
    config = TransportConfig("stdio", command=sys.executable, args=(str(server),))
    manager = McpConnectionManager(max_result_bytes=1024)
    try:
        with pytest.raises(PluginPlatformError, match="plugin_message_limit"):
            async with asyncio.timeout(2):
                await manager.discover(identity(), config)
        assert manager.live_connections == 0
    finally:
        await manager.close()
