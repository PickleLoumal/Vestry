"""Offline synthetic catalog scaling probe; not a production SLO benchmark."""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from typing import Any

from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import ToolCatalogSpec, ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    _check_json_schema,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_search import CapabilitySearchIndex


async def synthetic_handler(_arguments: dict[str, Any]) -> dict[str, bool]:
    return {"ok": True}


def timed[T](operation: Callable[[], T]) -> tuple[T, float]:
    started = time.perf_counter()
    result = operation()
    return result, (time.perf_counter() - started) * 1000


def definitions(count: int) -> tuple[ToolDef, ...]:
    tools = []
    for index in range(count):
        schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {
                    "type": "string",
                    "description": f"Search query for resource {index}",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                **{
                    f"field{field}": {
                        "type": "string",
                        "description": "Optional source filter",
                    }
                    for field in range(6)
                },
            },
            "required": ["query"],
        }
        tools.append(
            ToolDef(
                name=f"plugin_{index // 10}_action_{index % 10}",
                input_schema=schema,
                handler=synthetic_handler,
                description_builder=(
                    f"Search records of plugin {index // 10} "
                    "for financial statements and messages"
                ),
                display=ToolDisplaySpec(capability_kind="read"),
                catalog=ToolCatalogSpec(
                    namespace=f"plugin_{index // 10}", exposure="searchable"
                ),
            )
        )
    return tuple(tools)


def benchmark(count: int) -> dict[str, Any]:
    _check_json_schema.cache_clear()
    tools = definitions(count)
    registry, registry_ms = timed(lambda: ToolRegistry(tools))
    request = ToolPoolRequest(mode="chat")
    snapshot, cold_ms = timed(
        lambda: compile_tool_execution_snapshot(registry, request)
    )
    cold_cache = _check_json_schema.cache_info()._asdict()
    _, warm_ms = timed(lambda: compile_tool_execution_snapshot(registry, request))
    warm_cache = _check_json_schema.cache_info()._asdict()
    index, index_ms = timed(lambda: CapabilitySearchIndex(registry))

    def search(namespace: str | None):
        return index.search(
            query="financial statements",
            namespace=namespace,
            exact=None,
            offset=0,
            limit=5,
        )

    _, search_ms = timed(lambda: search(None))
    _, namespace_search_ms = timed(lambda: search("plugin_0"))
    bindings, wrappers_ms = timed(
        lambda: build_runtime_tool_handlers(
            custom_tool_handlers=registry.handlers,
            registry=registry,
            attribution_run=AttributionRun.open(run_id="bench", session_id="bench"),
            tool_defs=snapshot.tool_defs,
        )
    )
    initial_wrapper_count = bindings.bound_count
    _, first_wrapper_ms = timed(lambda: bindings[tools[0].name])
    all_tools, render_ms = timed(
        lambda: snapshot.provider_tools([tool.tool_ref for tool in tools])
    )
    return {
        "tools": count,
        "plugins_at_10_tools": count // 10,
        "registry_ms": round(registry_ms, 1),
        "compile_cold_ms": round(cold_ms, 1),
        "compile_warm_ms": round(warm_ms, 1),
        "cold_schema_cache": cold_cache,
        "warm_schema_cache": warm_cache,
        "index_ms": round(index_ms, 1),
        "search_ms": round(search_ms, 1),
        "namespace_search_ms": round(namespace_search_ms, 1),
        "runtime_wrappers_ms": round(wrappers_ms, 3),
        "initial_runtime_wrappers": initial_wrapper_count,
        "first_runtime_wrapper_ms": round(first_wrapper_ms, 3),
        "bound_runtime_wrappers": bindings.bound_count,
        "initial_provider_tools": len(snapshot.provider_tools()),
        "all_discovered_provider_tools": len(all_tools),
        "all_discovered_render_ms": round(render_ms, 1),
        "all_discovered_json_bytes": len(json.dumps(all_tools).encode("utf-8")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", nargs="+", type=int, default=[100, 1000, 10000])
    args = parser.parse_args()
    if any(count < 10 or count % 10 for count in args.tools):
        parser.error("--tools values must be positive multiples of 10")
    for count in args.tools:
        print(json.dumps(benchmark(count)), flush=True)


if __name__ == "__main__":
    main()
