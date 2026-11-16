import gc
import json
import weakref
from dataclasses import replace
from unittest.mock import Mock

import pytest

from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import (
    LazyToolHandlerBindings,
    NativeToolAdapter,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
)
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    resolve_effective_tool_call,
)
from vestry.orchestrator.tool_pool import (
    MAX_ACTIVE_SEARCHABLE_SCHEMA_BYTES,
    ToolContractCompilationError,
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.orchestrator.tool_search import CapabilitySearchHandler


async def handler(arguments):
    return {"value": arguments.get("query", "")}


def tool(index, *, description="Read records", capability_id=None):
    return ToolDef(
        name=f"wire_{index}",
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string", "description": str(index)}},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder=description,
        catalog=ToolCatalogSpec(
            namespace=f"plugin_{index // 10}",
            capability_id=capability_id,
            exposure="searchable",
        ),
        display=ToolDisplaySpec(capability_kind="read"),
    )


def test_warm_requests_do_not_revalidate_a_thousand_unused_schemas(monkeypatch):
    from vestry.orchestrator import tool_pool

    registry = ToolRegistry(tuple(tool(index) for index in range(1100)))
    cold = compile_tool_execution_snapshot(registry)
    spy = Mock(side_effect=AssertionError("immutable contract must not be recompiled"))
    monkeypatch.setattr(tool_pool, "_validate_execution_contract", spy)
    warm = compile_tool_execution_snapshot(registry, ToolPoolRequest(provider="openai"))
    assert not spy.called
    assert cold.handlers is warm.handlers is registry.handlers
    assert warm.provider_tools() == []


def test_new_revision_is_validated_even_when_old_revision_was_accepted():
    original = tool(0)
    compile_tool_execution_snapshot(ToolRegistry((original,)))
    malformed = replace(original, input_schema={"type": "not-json-schema"})
    with pytest.raises(ToolContractCompilationError):
        compile_tool_execution_snapshot(ToolRegistry((malformed,)))


def test_partial_catalog_rebuild_validates_only_changed_contracts(monkeypatch):
    from vestry.orchestrator import tool_pool

    original = ToolRegistry(tuple(tool(index) for index in range(1100)))
    compile_tool_execution_snapshot(original)
    validate = Mock(wraps=tool_pool._validate_execution_contract)
    monkeypatch.setattr(tool_pool, "_validate_execution_contract", validate)
    changed = replace(original.tool_defs[-1], description_builder="Revised action")
    rebuilt = ToolRegistry((*original.tool_defs[:-1], changed))
    compile_tool_execution_snapshot(rebuilt)
    assert validate.call_count == 1
    assert validate.call_args.args[0].name == changed.name


def test_active_set_bounds_schemas_and_retains_newest_discoveries():
    definitions = tuple(tool(index) for index in range(1000))
    snapshot = compile_tool_execution_snapshot(ToolRegistry(definitions))
    refs = [entry.tool_ref for entry in definitions]
    exposed = snapshot.provider_tools(refs)
    assert len(exposed) == 64
    assert [entry["name"] for entry in exposed] == [
        entry.name for entry in definitions[-64:]
    ]
    # Eviction from the model declaration does not lose a pending call's identity.
    assert snapshot.get_tool_def_by_ref(refs[0]) is not None
    assert snapshot.provider_tools(refs, pinned_refs=(refs[0],))[0]["name"] != "missing"
    assert "wire_0" in {
        entry["name"] for entry in snapshot.provider_tools(refs, pinned_refs=(refs[0],))
    }
    assert len(json.dumps(exposed).encode()) < MAX_ACTIVE_SEARCHABLE_SCHEMA_BYTES


def test_active_byte_budget_cannot_be_bypassed_by_one_large_tool():
    giant = tool(0, description="x" * MAX_ACTIVE_SEARCHABLE_SCHEMA_BYTES)
    snapshot = compile_tool_execution_snapshot(ToolRegistry((giant,)))
    assert snapshot.provider_tools((giant.tool_ref,)) == []
    with pytest.raises(ToolContractCompilationError, match="budget"):
        snapshot.provider_tools((giant.tool_ref,), pinned_refs=(giant.tool_ref,))


def test_provider_declaration_cache_does_not_expose_mutable_shared_schema():
    definition = tool(0)
    snapshot = compile_tool_execution_snapshot(ToolRegistry((definition,)))
    first = snapshot.provider_tools((definition.tool_ref,))
    first[0]["parameters"]["properties"]["query"]["type"] = "integer"
    assert (
        snapshot.provider_tools((definition.tool_ref,))[0]["parameters"]["properties"][
            "query"
        ]["type"]
        == "string"
    )


@pytest.mark.asyncio
async def test_run_handlers_are_lazy_and_keep_publication_pipeline():
    registry = ToolRegistry(tuple(tool(index) for index in range(1000)))
    snapshot = compile_tool_execution_snapshot(registry)
    bindings = build_runtime_tool_handlers(
        custom_tool_handlers=registry.handlers,
        registry=registry,
        tool_defs=registry.tool_defs,
        attribution_run=AttributionRun.open(run_id="scale", session_id="scale"),
    )
    assert isinstance(bindings, LazyToolHandlerBindings)
    rebound = snapshot.with_runtime_handlers(bindings)
    assert bindings.bound_count == 0
    outcome = await rebound.get_handler("wire_10")({"query": "test"}, call_id="call-10")
    assert outcome.succeeded
    assert outcome.canonical_payload()["value"] == "test"
    assert bindings.bound_count == 1
    assert rebound.recompile(rebound.request).handlers is bindings
    assert bindings.bound_count == 1


def test_qualified_capability_identity_is_independent_of_wire_name():
    first = tool(0, capability_id="vendor/a/account/1/issues.search")
    second = tool(1, capability_id="vendor/b/account/2/issues.search")
    registry = ToolRegistry((first, second))
    assert registry.resolve_ref(first.tool_ref).name == "wire_0"
    assert registry.get(second.catalog.capability_id).name == "wire_1"
    assert first.tool_ref.startswith("vendor/a/account/1/issues.search@")


@pytest.mark.asyncio
async def test_search_reuses_index_and_rejects_irrelevant_or_oversized_tools():
    giant = tool(0, description="x" * MAX_ACTIVE_SEARCHABLE_SCHEMA_BYTES)
    normal = tool(1, description="Retrieve business invoices")
    registry = ToolRegistry((giant, normal))
    first, second = CapabilitySearchHandler(registry), CapabilitySearchHandler(registry)
    assert first._index is second._index
    no_match = await first({"query": "unmatchedwordzz"})
    assert no_match["results"] == []
    giant_match = await first({"exact": giant.tool_ref})
    assert giant_match["discovery_grants"] == []
    assert giant_match["omission_reason"] == "discovery_budget_exceeded"
    normal_match = await first({"query": "invoices", "namespace": "plugin_0"})
    assert [result["name"] for result in normal_match["results"]] == [normal.name]


def test_multiple_contract_versions_use_explicit_refs():
    first = tool(0, capability_id="vendor/plugin/search")
    second = replace(
        first,
        name="wire_v2",
        catalog=replace(first.catalog, contract_version="2"),
    )
    registry = ToolRegistry((first, second))
    assert registry.get("vendor/plugin/search") is None
    assert registry.resolve_ref("vendor/plugin/search@1").name == "wire_0"
    assert registry.resolve_ref("vendor/plugin/search@2").name == "wire_v2"


def test_discovery_history_does_not_bypass_step_activation():
    definition = tool(0)
    registry = ToolRegistry((definition,))
    snapshot = compile_tool_execution_snapshot(registry)
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=definition.tool_ref,
            schema_digest=definition.schema_digest,
            catalog_revision=registry.catalog_revision,
            discovered_at_turn=0,
            source="exact",
        )
    )
    state.provider_exposed_tool_refs = frozenset()
    with pytest.raises(ToolInvocationResolutionError, match="Reactivate"):
        resolve_effective_tool_call(
            call_id="old-discovery",
            wire_tool_name=definition.name,
            wire_arguments={},
            snapshot=snapshot,
            runtime_state=state,
        )
    state.provider_exposed_tool_refs = frozenset({definition.tool_ref})
    resolved = resolve_effective_tool_call(
        call_id="reactivated",
        wire_tool_name=definition.name,
        wire_arguments={},
        snapshot=snapshot,
        runtime_state=state,
    )
    assert resolved.tool_ref == definition.tool_ref
    # Durable resume rebuilds the model step; stale declaration state is omitted.
    assert (
        ToolRuntimeState.from_dict(state.to_dict()).provider_exposed_tool_refs is None
    )


def test_lazy_run_closures_are_not_retained_in_shared_registry():
    registry = ToolRegistry((tool(0),))
    snapshot = compile_tool_execution_snapshot(registry)
    bindings = build_runtime_tool_handlers(
        custom_tool_handlers=registry.handlers,
        registry=registry,
        tool_defs=registry.tool_defs,
        attribution_run=AttributionRun.open(run_id="disposable", session_id="chat"),
    )
    rebound = snapshot.with_runtime_handlers(bindings)
    wrapper = rebound.get_handler("wire_0")
    wrapper_ref = weakref.ref(wrapper)
    bindings_ref = weakref.ref(bindings)
    del wrapper, rebound, bindings
    gc.collect()
    assert wrapper_ref() is None
    assert bindings_ref() is None
    assert registry.handlers["wire_0"] is handler


def test_warm_contract_cache_does_not_cache_live_request_admission():
    from vestry.orchestrator.tool_contract import ToolSemanticsSpec

    enabled = {"value": True}
    definition = replace(
        tool(0),
        semantics=ToolSemanticsSpec(
            is_enabled=lambda _request: enabled["value"],
        ),
    )
    registry = ToolRegistry((definition,))
    first = compile_tool_execution_snapshot(registry)
    assert first.provider_tools((definition.tool_ref,))
    enabled["value"] = False
    repeated = compile_tool_execution_snapshot(registry)
    assert repeated.provider_tools((definition.tool_ref,)) == []


def test_shared_projection_cache_does_not_reuse_request_dependent_descriptions():
    definition = replace(
        tool(0),
        description_builder=lambda request: (
            request.model if request is not None else "Generic description"
        ),
    )
    registry = ToolRegistry((definition,))
    first = compile_tool_execution_snapshot(registry, ToolPoolRequest(model="model-a"))
    second = compile_tool_execution_snapshot(registry, ToolPoolRequest(model="model-b"))
    assert first.provider_tools((definition.tool_ref,))[0]["description"] == "model-a"
    assert second.provider_tools((definition.tool_ref,))[0]["description"] == "model-b"


def test_shared_projection_cache_does_not_reuse_native_request_payloads():
    definition = ToolDef(
        name="native_search",
        input_schema=None,
        handler=NativeToolAdapter(
            name="web_search",
            payload_builder=lambda request: {
                "type": "web_search",
                "user_location": {"type": "approximate", "city": request.model},
            },
        ),
        catalog=ToolCatalogSpec(exposure="searchable"),
        display=ToolDisplaySpec(capability_kind="search"),
    )
    registry = ToolRegistry((definition,))
    first = compile_tool_execution_snapshot(registry, ToolPoolRequest(model="London"))
    second = compile_tool_execution_snapshot(registry, ToolPoolRequest(model="Tokyo"))
    assert (
        first.provider_tools((definition.tool_ref,))[0]["user_location"]["city"]
        == "London"
    )
    assert (
        second.provider_tools((definition.tool_ref,))[0]["user_location"]["city"]
        == "Tokyo"
    )
