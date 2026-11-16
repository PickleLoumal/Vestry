"""Discovery applies the execution scope before ranking or pagination."""

from dataclasses import replace

import pytest

from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import (
    PluginCapabilitySource,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest, ToolRegistry
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_search import CapabilitySearchHandler
from vestry.orchestrator.tools.spec import _tool_search_def


async def execute(_arguments):
    return {"summary": "complete"}


def capability(index, **catalog):
    return ToolDef(
        name=f"action_{index:02}",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=execute,
        display=ToolDisplaySpec(capability_kind="read"),
        description_builder="Retrieve business records",
        catalog=ToolCatalogSpec(namespace="records", exposure="searchable", **catalog),
    )


@pytest.mark.asyncio
async def test_runtime_search_filters_before_ranking_and_browse_pagination():
    search = CapabilitySearchHandler()
    definitions = tuple(capability(index) for index in range(12))
    registry = ToolRegistry((_tool_search_def(handler=search), *definitions))
    search.bind_registry(registry)
    request = ToolPoolRequest(
        mode="automation",
        enabled_tool_names=frozenset({"tool_search", "action_09", "action_11"}),
    )
    scoped = build_runtime_tool_handlers(
        custom_tool_handlers=registry.handlers,
        registry=registry,
        tool_defs=registry.tool_defs,
        request_ctx=request,
        attribution_run=AttributionRun.open(run_id="discovery", session_id="chat"),
    )["tool_search"]
    result = (
        await scoped({"query": "records", "limit": 1}, call_id="rank")
    ).canonical_payload()
    assert [item["name"] for item in result["results"]] == ["action_09"]
    page = (await scoped({"offset": 1, "limit": 1}, call_id="page")).canonical_payload()
    assert [item["name"] for item in page["results"]] == ["action_11"]
    assert (await scoped({"exact": "action_00"}, call_id="exact")).canonical_payload()[
        "results"
    ] == []
    # The same immutable index remains usable by another actor/request scope.
    assert len((await search({"query": "records", "limit": 20}))["results"]) == 12
    assert search.for_request(request)._index is search._index


@pytest.mark.asyncio
async def test_search_admits_provider_disabled_and_dynamic_policy_before_top_k():
    definitions = (
        capability(0, provider_compatibility=("anthropic",)),
        capability(1),
        replace(capability(2), semantics=ToolSemanticsSpec(is_enabled=lambda _: False)),
        capability(3, readiness="unavailable"),
        capability(4),
    )
    search = CapabilitySearchHandler(
        ToolRegistry(definitions),
        request=ToolPoolRequest(
            provider="openai", disabled_tool_names=frozenset({"action_01"})
        ),
    )
    assert [
        item["name"]
        for item in (await search({"query": "records", "limit": 1}))["results"]
    ] == ["action_04"]
    for definition in definitions[:-1]:
        assert (await search({"exact": definition.tool_ref}))["discovery_grants"] == []


@pytest.mark.asyncio
async def test_product_and_account_identity_are_searchable_and_filterable():
    source = PluginCapabilitySource(
        package_id="acme.crm",
        package_name="CustomerOrbit",
        installation_id="installation-1",
        connector_id="records-api",
        connection_id="connection-sales",
        account_label="SalesWorkspace",
    )
    first = capability(
        0, plugin=source, server_instructions="Resolve record IDs before updates."
    )
    second = capability(
        1, plugin=source, server_instructions=first.catalog.server_instructions
    )
    third = capability(
        2,
        plugin=replace(
            source, connection_id="connection-support", account_label="SupportWorkspace"
        ),
    )
    search = CapabilitySearchHandler(ToolRegistry((first, second, third)))
    product = await search(
        {"query": "CustomerOrbit", "connection_id": source.connection_id}
    )
    assert {item["name"] for item in product["results"]} == {first.name, second.name}
    assert len(product["server_contexts"]) == 1
    assert product["server_contexts"][0]["trust"] == "external_untrusted"
    assert (
        product["server_contexts"][0]["plugin"]["connection_id"] == source.connection_id
    )
    account = await search({"query": "SupportWorkspace", "package_id": "acme.crm"})
    assert [item["name"] for item in account["results"]] == [third.name]
    assert "server_contexts" not in account
    assert (
        await search({"exact": first.tool_ref, "connection_id": "connection-support"})
    )["results"] == []
