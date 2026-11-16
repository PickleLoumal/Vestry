"""Real SDK stdio/HTTP interoperability and adapter authorization contracts."""

from __future__ import annotations

import asyncio
import socket
import sys

import pytest
import uvicorn
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import (
    CallToolResult,
    ImageContent,
    TextContent,
    Tool,
    ToolAnnotations,
    ToolExecution,
)

from vestry.orchestrator.tool_outcome import (
    ToolHandlerExecutionState,
    ToolOutcomeKind,
    ToolSideEffectState,
)
from vestry.orchestrator.tool_policy import PermissionDecision, ToolPermissionContext
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_runtime_context import (
    ToolInvocationContext,
    reset_active_tool_invocation_context,
    set_active_tool_invocation_context,
)
from vestry.plugins.platform.adapter import (
    McpBinding,
    build_mcp_tools,
    mcp_evidence,
    unsupported_mcp_tools,
)
from vestry.plugins.platform.models import PluginPlatformError
from vestry.plugins.platform.transport import (
    ConnectionIdentity,
    McpConnectionManager,
    ServerMetadata,
    ToolCatalog,
    TransportConfig,
)

STDIO_SERVER = """
import asyncio
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, CallToolResult, TextContent, ImageContent
server=Server("vestry-integration-fixture")
@server.list_tools()
async def tools():
    schema={"type":"object","properties":{"query":{"type":"string"}},
            "required":["query"]}
    return [Tool(name="records.search", description="Find records",
                 inputSchema=schema,outputSchema=schema)]
@server.call_tool()
async def call(name, arguments):
    return CallToolResult(content=[
        TextContent(type="text",text=arguments["query"]),
        ImageContent(type="image",mimeType="image/png",data="aGVsbG8=")],
        structuredContent={"query":arguments["query"]})
async def main():
    async with stdio_server() as streams:
        await server.run(*streams,server.create_initialization_options())
asyncio.run(main())
"""


def identity(session="chat"):
    return ConnectionIdentity("actor", "connection", 1, 1, session)


@pytest.mark.asyncio
async def test_real_stdio_sdk_discovery_call_and_clean_shutdown(tmp_path):
    server = tmp_path / "server.py"
    server.write_text(STDIO_SERVER)
    config = TransportConfig("stdio", command=sys.executable, args=(str(server),))
    manager = McpConnectionManager(max_connections=1)
    try:
        catalog = await manager.discover(identity(), config)
        assert [tool.name for tool in catalog.tools] == ["records.search"]
        assert await manager.discover(identity(), config) is catalog
        result = await manager.call_tool(
            identity(),
            config,
            "records.search",
            {"query": "fixture"},
            expected_revision=catalog.revision,
        )
        assert result.structuredContent == {"query": "fixture"}
        assert [block.type for block in result.content] == ["text", "image"]
        assert result.content[1].data == "aGVsbG8="
    finally:
        await manager.close()
    assert manager.live_connections == 0
    assert not manager._owners


@pytest.mark.asyncio
async def test_real_streamable_http_sdk_transport():
    server = Server("vestry-http-fixture")

    @server.list_tools()
    async def tools():
        return [Tool(name="echo", inputSchema={"type": "object", "properties": {}})]

    @server.call_tool()
    async def call(_name, _arguments):
        return [TextContent(type="text", text="HTTP fixture")]

    sessions = StreamableHTTPSessionManager(server, json_response=True)

    async def app(scope, receive, send):
        await sessions.handle_request(scope, receive, send)

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(32)
    port = listener.getsockname()[1]
    host = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
    manager = McpConnectionManager()
    async with sessions.run():
        task = asyncio.create_task(host.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not host.started:
                    await asyncio.sleep(0.01)
            config = TransportConfig("http", url=f"http://127.0.0.1:{port}/mcp")
            catalog = await manager.discover(identity(), config)
            result = await manager.call_tool(
                identity(), config, "echo", {}, expected_revision=catalog.revision
            )
            assert result.content[0].text == "HTTP fixture"
        finally:
            await manager.close()
            host.should_exit = True
            await asyncio.wait_for(task, 5)
            listener.close()


@pytest.mark.asyncio
async def test_http_redirect_never_sends_a_second_request_or_credentials():
    requests = []

    async def redirect_app(scope, _receive, send):
        requests.append(scope["path"])
        await send(
            {
                "type": "http.response.start",
                "status": 307,
                "headers": [(b"location", b"/private"), (b"content-length", b"0")],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(32)
    port = listener.getsockname()[1]
    host = uvicorn.Server(
        uvicorn.Config(redirect_app, lifespan="off", log_level="error")
    )
    task = asyncio.create_task(host.serve(sockets=[listener]))
    manager = McpConnectionManager()
    try:
        async with asyncio.timeout(5):
            while not host.started:
                await asyncio.sleep(0.01)
        config = TransportConfig(
            "http",
            url=f"http://127.0.0.1:{port}/mcp",
            headers={"Authorization": "Bearer synthetic-test-token"},
        )
        with pytest.raises(PluginPlatformError, match="plugin_http_redirect_denied"):
            await manager.discover(identity(), config)
        assert requests and all(path == "/mcp" for path in requests)
    finally:
        await manager.close()
        host.should_exit = True
        await asyncio.wait_for(task, 5)
        listener.close()


class ManagerFixture:
    def __init__(self):
        self.calls = []

    async def call_tool(self, *args, **kwargs):
        if kwargs.get("before_call") is not None:
            kwargs["before_call"]()
        self.calls.append((args, kwargs))
        return CallToolResult(
            content=[
                TextContent(type="text", text="source"),
                ImageContent(type="image", mimeType="image/png", data="aGVsbG8="),
            ],
            structuredContent={"value": 1},
        )


def binding(connection="connection"):
    return McpBinding(
        "actor", "publisher.package", "installation", "r1", "connector", connection, 1
    )


def catalog(schema=None):
    return ToolCatalog(
        (
            Tool(
                name="records.search",
                description="Search records",
                annotations=ToolAnnotations(readOnlyHint=True),
                inputSchema=schema or {"type": "object", "properties": {}},
            ),
        ),
        "a" * 64,
    )


def invocation(tool):
    return ToolInvocationContext(
        actor_id="actor",
        user_id="actor",
        session_id="chat",
        run_id="run",
        canonical_call_id="call",
        provider_call_id="call",
        provider_turn=0,
        tool_ref=tool.tool_ref,
        tool_snapshot_id=None,
        ledger_id=None,
    )


@pytest.mark.asyncio
async def test_adapter_identity_host_approval_and_typed_content():
    manager = ManagerFixture()
    config = TransportConfig(
        "http",
        url="https://example.invalid/mcp",
        headers={"Authorization": "SECRET_CANARY"},
    )
    tools = build_mcp_tools(
        manager,
        binding(),
        config,
        catalog(),
        lambda _binding, _tool: PermissionDecision.ask(),
    )
    other = build_mcp_tools(
        manager,
        binding("second-account"),
        config,
        catalog(),
        lambda _binding, _tool: PermissionDecision.ask(),
    )
    assert tools[0].name != other[0].name
    assert tools[0].tool_ref != other[0].tool_ref
    assert len(tools[0].name) <= 64
    assert tools[0].catalog.permission_class == "write"
    snapshot = compile_tool_execution_snapshot(ToolRegistry((*tools, *other)))
    assert "SECRET_CANARY" not in repr(snapshot)
    decision = tools[0].permissions.check_permissions(
        ToolPermissionContext(
            "call", tools[0].name, {}, tools[0], ToolPoolRequest(), "actor", "chat"
        )
    )
    assert decision.decision == "ask"
    token = set_active_tool_invocation_context(invocation(tools[0]))
    try:
        result = await tools[0].handler({})
    finally:
        reset_active_tool_invocation_context(token)
    assert result["structuredContent"] == {"value": 1}
    assert [block["type"] for block in result["content"]] == ["text", "image"]
    assert manager.calls[0][0][0].session_scope == "chat"


@pytest.mark.asyncio
async def test_revoked_binding_blocks_execution_after_initial_approval():
    manager = ManagerFixture()
    enabled = True

    def authorize(_binding, _tool):
        return (
            PermissionDecision.allow()
            if enabled
            else PermissionDecision.deny(reason="revoked")
        )

    tool = build_mcp_tools(
        manager,
        binding(),
        TransportConfig("http", url="https://example.invalid"),
        catalog(),
        authorize,
    )[0]
    token = set_active_tool_invocation_context(invocation(tool))
    try:
        enabled = False
        result = await tool.handler({})
    finally:
        reset_active_tool_invocation_context(token)
    assert result.kind is ToolOutcomeKind.BLOCKED
    assert manager.calls == []


@pytest.mark.parametrize("reference_key", ["$ref", "$dynamicRef", "$recursiveRef"])
def test_remote_schema_cannot_fetch_external_references(reference_key):
    schema = {
        "type": "object",
        "properties": {"secret": {reference_key: "https://example.invalid/schema"}},
    }
    with pytest.raises(PluginPlatformError, match="external_schema_reference"):
        build_mcp_tools(
            ManagerFixture(),
            binding(),
            TransportConfig("http", url="https://example.invalid"),
            catalog(schema),
            lambda _binding, _tool: PermissionDecision.ask(),
        )


def test_structured_evidence_preserves_remote_member_names():
    from vestry.attribution.source_locator import resolve_source_locator

    output = {
        "content": [],
        "structuredContent": {"price.usd": 12.5, "a/b~c": [7]},
        "package_id": "example",
        "capability_id": "example/search",
        "source_label": "Fixture",
        "source_revision": "a" * 64,
    }
    observations = mcp_evidence(output)
    assert len(observations) == 2
    assert [
        resolve_source_locator(output, item.locator)[0] for item in observations
    ] == [12.5, 7]


def test_required_task_protocol_is_not_advertised_as_synchronous_tool():
    catalog = ToolCatalog(
        tuple(
            Tool(
                name=name,
                inputSchema={"type": "object", "properties": {}},
                execution=ToolExecution(taskSupport=support),
            )
            for name, support in (
                ("sync", "forbidden"),
                ("either", "optional"),
                ("task", "required"),
            )
        ),
        "a" * 64,
        ServerMetadata(
            instructions="Find identifiers before writing.",
            capabilities_json='{"tasks":{"requests":{"tools":{"call":{}}}}}',
        ),
    )
    assert unsupported_mcp_tools(catalog) == {
        "task": "plugin_task_protocol_unsupported"
    }
    tools = build_mcp_tools(
        ManagerFixture(),
        binding(),
        TransportConfig("http", url="https://example.invalid"),
        catalog,
        lambda _binding, _name: PermissionDecision.allow(),
    )
    assert {tool.display.search_hint for tool in tools} == {"sync", "either"}
    assert all(
        tool.catalog.server_instructions == catalog.metadata.instructions
        for tool in tools
    )


@pytest.mark.asyncio
async def test_adapter_authorizes_the_exact_remote_tool_at_dispatch():
    checked = []

    def authorize(current_binding, remote_name):
        checked.append((current_binding, remote_name))
        return PermissionDecision.allow()

    tool = build_mcp_tools(
        ManagerFixture(),
        binding(),
        TransportConfig("http", url="https://example.invalid"),
        catalog(),
        authorize,
    )[0]
    token = set_active_tool_invocation_context(invocation(tool))
    try:
        await tool.handler({})
    finally:
        reset_active_tool_invocation_context(token)
    assert checked == [(binding(), "records.search")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code",
    [
        "plugin_toolset_changed",
        "plugin_connection_queue_full",
        "plugin_dispatch_timeout",
    ],
)
async def test_pre_dispatch_failure_is_not_an_uncertain_write(code):
    class UnavailableManager:
        async def call_tool(self, *_args, **_kwargs):
            raise PluginPlatformError(code)

    tool = build_mcp_tools(
        UnavailableManager(),
        binding(),
        TransportConfig("http", url="https://example.invalid"),
        catalog(),
        lambda _binding, _name: PermissionDecision.allow(),
    )[0]
    token = set_active_tool_invocation_context(invocation(tool))
    try:
        outcome = await tool.handler({})
    finally:
        reset_active_tool_invocation_context(token)
    assert outcome.execution_state is ToolHandlerExecutionState.NOT_STARTED
    assert outcome.side_effect_state is ToolSideEffectState.NONE
    assert outcome.error_code == code


@pytest.mark.asyncio
async def test_invalid_response_after_dispatch_has_uncertain_outcome():
    manager = ManagerFixture()
    remote = (
        catalog()
        .tools[0]
        .model_copy(
            update={
                "outputSchema": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                }
            }
        )
    )
    tool = build_mcp_tools(
        manager,
        binding(),
        TransportConfig("http", url="https://example.invalid"),
        ToolCatalog((remote,), "a" * 64),
        lambda _binding, _name: PermissionDecision.allow(),
    )[0]
    token = set_active_tool_invocation_context(invocation(tool))
    try:
        outcome = await tool.handler({})
    finally:
        reset_active_tool_invocation_context(token)
    assert len(manager.calls) == 1
    assert outcome.kind is ToolOutcomeKind.EXECUTION_UNCERTAIN
    assert outcome.error_code == "plugin_output_schema_invalid"
