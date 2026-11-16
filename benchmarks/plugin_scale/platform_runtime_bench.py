"""Offline production-path benchmark of large installed plugin catalogs.

Fixture ingestion is excluded: content-addressed packages are prepared normally,
then one actor record is seeded. Compilation, metadata caching, MCP session
isolation and incremental refresh use production code. A fake remote endpoint
serves only tool metadata; this does not measure 1,000 live servers or network I/O.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import resource
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from mcp.types import ListToolsResult, Tool

from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.orchestrator.tool_search import CapabilitySearchHandler
from vestry.orchestrator.tools.spec import _tool_search_def
from vestry.plugins.platform.models import (
    Connection,
    ConnectorBinding,
    ConnectorSpec,
    Installation,
    PluginManifest,
)
from vestry.plugins.platform.runtime import PluginPlatform
from vestry.plugins.platform.store import MAX_ACTOR_INSTALLATIONS, PluginStore
from vestry.plugins.platform.transport import (
    ConnectionIdentity,
    McpConnectionManager,
    TransportConfig,
)

TOOLS = tuple(
    Tool(
        name=f"search_{index}",
        description=f"Search business records {index}",
        inputSchema={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "additionalProperties": False,
        },
    )
    for index in range(10)
)


async def benchmark(count: int):
    current_tools = TOOLS

    class Session:
        async def initialize(self):
            return None

        async def list_tools(self, cursor=None):
            assert cursor is None
            return ListToolsResult(tools=list(current_tools))

    @asynccontextmanager
    async def factory(_config, _changed, **_options):
        yield Session()

    with tempfile.TemporaryDirectory(prefix="vestry-plugin-benchmark-") as temp:
        store = PluginStore(Path(temp))
        manager = McpConnectionManager(session_factory=factory)
        platform = PluginPlatform(store, manager, allowed_http_hosts=("example.test",))
        config = TransportConfig(transport="http", url="https://example.test/mcp")
        catalog = await manager.discover(
            ConnectionIdentity("alice", "c0", 1, 1, "discovery"), config
        )
        encoded_catalog = json.dumps(catalog.to_payload()).encode()
        record = {
            "owner_id": "alice",
            "generation": 0,
            "capability_generation": 0,
            "installations": {},
            "connections": {},
        }
        for index in range(count):
            spec = ConnectorSpec(id="api", transport="http", url=config.url)
            revision = store.packages.prepare(
                PluginManifest(
                    package_id=f"example.{index}",
                    name=f"Example {index}",
                    version="1",
                    connectors=(spec,),
                )
            )
            connection = Connection(
                id=f"c{index}",
                owner_id="alice",
                connector_id="api",
                transport="http",
                url=config.url,
                status="ready",
            )
            installation = Installation(
                id=f"i{index}",
                owner_id="alice",
                package_id=f"example.{index}",
                revision_id=revision.revision_id,
                bindings=(
                    ConnectorBinding(connector_id="api", connection_id=connection.id),
                ),
            )
            record["installations"][installation.id] = installation.model_dump(
                mode="json"
            )
            record["connections"][connection.id] = connection.model_dump(mode="json")
            manager.cache_catalog(
                ConnectionIdentity("alice", connection.id, 1, 1, "seed"),
                config,
                catalog,
            )
            store._atomic_write(
                store.catalog_path("alice", connection), encoded_catalog
            )
        store._write("alice", record)
        search = CapabilitySearchHandler()
        native = ToolRegistry((_tool_search_def(handler=search),))
        search.bind_registry(native)
        base = compile_tool_execution_snapshot(native)
        await platform.start()
        output = {"installations": count, "tools": count * 10}

        async def measure(label):
            gaps = []
            done = asyncio.Event()

            async def heartbeat():
                while not done.is_set():
                    started = time.perf_counter()
                    await asyncio.sleep(0.005)
                    gaps.append(max(0.0, time.perf_counter() - started - 0.005))

            pulse = asyncio.create_task(heartbeat())
            await asyncio.sleep(0)
            started = time.perf_counter()
            snapshot = await platform.extend_snapshot(base, "alice")
            output[label + "_ms"] = round((time.perf_counter() - started) * 1000, 3)
            done.set()
            await pulse
            output[label + "_max_loop_lag_ms"] = round(max(gaps, default=0) * 1000, 3)
            return snapshot

        try:
            first = await measure("cold")
            assert len(first.registry.tool_defs) == count * 10 + 1
            warm = await measure("warm")
            assert warm.registry is first.registry
            await manager.discover(
                ConnectionIdentity("bob", "cb", 1, 1, "chat"), config
            )
            other_actor = await measure("unrelated_actor")
            assert other_actor.registry is first.registry
            await manager.discover(
                ConnectionIdentity("alice", "c0", 1, 1, "another-chat"), config
            )
            new_chat = await measure("same_catalog_new_chat")
            assert new_chat.registry is first.registry
            current_tools = tuple(
                tool.model_copy(update={"description": tool.description + " updated"})
                for tool in TOOLS
            )
            await manager.discover(
                ConnectionIdentity("alice", "c0", 1, 1, "discovery"),
                config,
                refresh=True,
            )
            changed = await measure("one_connection_changed")
            reused = sum(
                changed.registry.get(tool.name) is tool
                for tool in first.registry.tool_defs
                if tool.name != "tool_search"
            )
            assert reused == (count - 1) * 10
            updated = tuple(
                tool
                for tool in changed.registry.tool_defs
                if tool.catalog.plugin is not None
                and tool.catalog.plugin.connection_id == "c0"
            )
            assert len(updated) == 10
            assert all(
                "updated" in tool.render_description()
                and tool.tool_ref != first.registry.get(tool.name).tool_ref
                for tool in updated
            )
            assert len(platform._registries) == 1
            output.update(
                {
                    "reused_definitions_after_change": reused,
                    "updated_component_tools": len(updated),
                    "retained_actor_views": len(platform._registries),
                    "retained_components": len(platform._components),
                    "view_accounted_bytes": platform._registries.size_bytes,
                    "component_accounted_bytes": platform._components.size_bytes,
                    "initial_provider_tools": len(changed.provider_tools()),
                    "max_rss_mib_linux": round(
                        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1
                    ),
                }
            )
            assert output["initial_provider_tools"] == 1
            return output
        finally:
            await platform.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugins", type=int, default=1000)
    args = parser.parse_args()
    if not 1 <= args.plugins <= MAX_ACTOR_INSTALLATIONS:
        parser.error(f"--plugins must be between 1 and {MAX_ACTOR_INSTALLATIONS}")
    print(json.dumps(asyncio.run(benchmark(args.plugins)), indent=2))


if __name__ == "__main__":
    main()
