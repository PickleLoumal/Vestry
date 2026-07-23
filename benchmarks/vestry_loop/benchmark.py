#!/usr/bin/env python3
"""Offline characterization across the old graph and native Vestry Loop.

This benchmark is deliberately offline.  It makes no provider, database, or
network calls and therefore never reports synthetic token usage as real cost.
An archived old source measures its StateGraph path; a native-loop source marks
that legacy probe unavailable instead of importing a removed dependency. Live
cost and end-to-end latency are a separate acceptance run.
"""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import importlib.metadata
import json
import operator
import os
import platform
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

REPO_ROOT = Path(
    os.environ.get(
        "VESTRY_BENCHMARK_SOURCE_ROOT",
        Path(__file__).resolve().parents[2],
    )
).resolve()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseTextDelta,
)
from vestry.orchestrator.prompts.system import (
    UNIFIED_AGENT_SYSTEM_PROMPT,
    build_unified_system_prompt,
)
from vestry.orchestrator.tool_pool import assemble_tool_pool
from vestry.orchestrator.tools import ResponseToolRegistry, create_tool_registry
from vestry.presentation.dependencies.providers import get_tool_definition_registry
from vestry.runtime.skills.catalog_formatter import (
    format_skill_catalog_markdown,
    skill_runtime_section,
)
from vestry.runtime.skills.constants import ALWAYS_LOADED_SKILL_IDS
from vestry.runtime.skills.models import UserSkillPreferences
from vestry.runtime.skills.registry import get_skill_registry
from vestry.runtime.skills.visibility import visible_skill_manifests

SCHEMA_VERSION = "vestry-loop-offline.v2"
DEFAULT_PHASE_COUNT = 7
DEFAULT_ITERATIONS = 250
DEFAULT_WARMUPS = 25
CLASSIFIER_QUERY = "你好"

SourceArm = Literal["legacy_stategraph", "native_vestry_loop"]

COMMON_SOURCE_PATHS = (
    "vestry/prompts/agents/strategist/unified-system-v1.md",
    "vestry/runtime/skills/catalog_formatter.py",
    "vestry/runtime/skills/library/fact-citation/SKILL.md",
    "vestry/orchestrator/tool_pool.py",
    "vestry/orchestrator/tools/registry.py",
)
LEGACY_SOURCE_PATHS = (
    "vestry/orchestrator/langgraph/skill_discovery.py",
    "vestry/orchestrator/responses_loop.py",
    "vestry/runtime/graph_service.py",
    "vestry/orchestrator/langgraph/graph.py",
    "vestry/orchestrator/langgraph/state.py",
)
NATIVE_SOURCE_PATHS = (
    "vestry/runtime/loop/prefetch.py",
    "vestry/runtime/loop/model_loop.py",
    "vestry/runtime/loop/event_stream.py",
    "vestry/runtime/loop/models.py",
    "vestry/runtime/loop/engine.py",
)


class _NoopDependency:
    """Construction-only dependency; no handler is executed in this benchmark."""


class _StreamBenchState(TypedDict):
    events: Annotated[list[dict[str, Any]], operator.add]
    step: int


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_text(value: str) -> str:
    return _sha256_bytes(value.encode("utf-8"))


def _text_metrics(value: str) -> dict[str, Any]:
    return {
        "chars": len(value),
        "utf8_bytes": len(value.encode("utf-8")),
        "lines": value.count("\n") + (1 if value else 0),
        "sha256": _sha256_text(value),
    }


def _json_metrics(value: Any) -> dict[str, Any]:
    compact = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return _text_metrics(compact)


def _run_git(*args: str) -> str | None:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.rstrip("\n")


def _package_version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _runtime_symbol(candidates: tuple[tuple[str, str], ...]) -> Any:
    errors: list[str] = []
    for module_name, symbol_name in candidates:
        try:
            module = importlib.import_module(module_name)
            return getattr(module, symbol_name)
        except (AttributeError, ImportError) as exc:
            errors.append(f"{module_name}.{symbol_name}: {exc}")
    raise ImportError("; ".join(errors))


def _source_arm() -> SourceArm:
    """Select exactly one runtime generation from source capabilities.

    A migration worktree can temporarily contain both generations.  The native
    event owner + engine contract wins as soon as all three source capabilities
    exist; the legacy branch is selected only for a historical archive that has
    no complete native loop.  This avoids probing an installed LangGraph wheel
    while benchmarking native source.
    """

    native_capabilities = (
        REPO_ROOT / "vestry/runtime/loop/engine.py",
        REPO_ROOT / "vestry/runtime/loop/event_stream.py",
        REPO_ROOT / "vestry/runtime/loop/models.py",
    )
    if all(path.is_file() for path in native_capabilities):
        return "native_vestry_loop"
    legacy_capabilities = (
        REPO_ROOT / "vestry/orchestrator/langgraph/graph.py",
        REPO_ROOT / "vestry/runtime/graph_service.py",
    )
    if all(path.is_file() for path in legacy_capabilities):
        return "legacy_stategraph"
    missing_native = [
        str(path.relative_to(REPO_ROOT))
        for path in native_capabilities
        if not path.is_file()
    ]
    missing_legacy = [
        str(path.relative_to(REPO_ROOT))
        for path in legacy_capabilities
        if not path.is_file()
    ]
    raise RuntimeError(
        "Benchmark source is neither a complete native Vestry Loop nor a "
        "complete legacy StateGraph snapshot; "
        f"missing_native={missing_native}, missing_legacy={missing_legacy}"
    )


def _legacy_model_loop_class() -> Any:
    if _source_arm() != "legacy_stategraph":
        raise RuntimeError("legacy model-loop probe requested for native source")
    # Historical replay only. Native source never imports this module directly.
    return _runtime_symbol(
        (("vestry.orchestrator.responses_loop", "ResponsesAgentLoop"),)
    )


def _native_loop_source() -> bool:
    return _source_arm() == "native_vestry_loop"


def _request_scope_registry(registry: ResponseToolRegistry, *, web: bool) -> Any:
    if _source_arm() == "native_vestry_loop":
        resolver = _runtime_symbol(
            (
                (
                    "vestry.runtime.loop.execution",
                    "scope_tool_registry_for_turn",
                ),
            )
        )
    else:
        # Historical replay only. Native source never imports this module.
        resolver = _runtime_symbol(
            (
                (
                    "vestry.orchestrator.langgraph.nodes",
                    "_request_scoped_tool_registry",
                ),
            )
        )
    return resolver(
        registry,
        request_metadata={"native_web_search_enabled": web},
    )


def _tool_pool_request(*, provider: str, model: str) -> Any:
    if _source_arm() == "native_vestry_loop":
        builder = _runtime_symbol(
            (
                (
                    "vestry.orchestrator.tool_pool",
                    "build_vestry_loop_tool_pool_request",
                ),
            )
        )
        return builder(provider=provider, model=model)
    # Historical replay only. Native source never constructs the removed route.
    builder = _runtime_symbol(
        (("vestry.orchestrator.tool_pool", "build_tool_pool_request"),)
    )
    return builder(
        provider=provider,
        model=model,
        route="langgraph",
        mode="chat",
    )


def _source_fingerprints() -> dict[str, Any]:
    arm = _source_arm()
    arm_paths = (
        NATIVE_SOURCE_PATHS
        if arm == "native_vestry_loop"
        else LEGACY_SOURCE_PATHS
    )
    fingerprints: dict[str, dict[str, Any]] = {}
    for relative in (*COMMON_SOURCE_PATHS, *arm_paths):
        path = REPO_ROOT / relative
        if not path.is_file():
            fingerprints[relative] = {"present": False}
            continue
        payload = path.read_bytes()
        fingerprints[relative] = {
            "present": True,
            "bytes": len(payload),
            "sha256": _sha256_bytes(payload),
        }
    return {
        "source_arm": arm,
        "selection_rule": (
            "native requires engine.py + event_stream.py + models.py; "
            "otherwise a complete archived StateGraph runtime is required"
        ),
        "files": fingerprints,
    }


def _environment() -> dict[str, Any]:
    source_commit = os.environ.get("VESTRY_BENCHMARK_SOURCE_COMMIT")
    source_mode = os.environ.get("VESTRY_BENCHMARK_SOURCE_MODE", "working_tree")
    source_clean_override = os.environ.get("VESTRY_BENCHMARK_SOURCE_CLEAN")
    raw_status = _run_git("status", "--porcelain=v1", "--untracked-files=all") or ""
    # The benchmark artifact is intentionally generated in-tree. Excluding its
    # own paths prevents the baseline file from changing its own dirty digest.
    status_lines = [
        line
        for line in raw_status.splitlines()
        if "benchmarks/vestry_loop/" not in line
    ]
    filtered_status = "\n".join(status_lines)
    runner_path = Path(__file__).resolve()
    runner_payload = runner_path.read_bytes()
    return {
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "repository_root": str(REPO_ROOT),
        "source_mode": source_mode,
        "source_arm": _source_arm(),
        "git": {
            "commit": source_commit or _run_git("rev-parse", "HEAD"),
            "branch": _run_git("branch", "--show-current"),
            "dirty_excluding_benchmark_artifact": (
                source_clean_override.strip().lower() not in {"1", "true", "yes"}
                if source_clean_override is not None
                else bool(status_lines)
            ),
            "status_entry_count_excluding_benchmark_artifact": len(status_lines),
            "status_porcelain_sha256_excluding_benchmark_artifact": (
                _sha256_text(filtered_status)
            ),
            "reproducibility_note": (
                "When dirty is true, commit alone cannot reproduce this snapshot; "
                "use the source and payload SHA-256 fingerprints below."
            ),
        },
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "executable": sys.executable,
        },
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "processor": platform.processor(),
        },
        "packages": {
            "langgraph": _package_version("langgraph"),
            "langchain-core": _package_version("langchain-core"),
            "pydantic": _package_version("pydantic"),
        },
        "benchmark_runner": {
            "path": str(runner_path),
            "bytes": len(runner_payload),
            "sha256": _sha256_bytes(runner_payload),
        },
        "source_fingerprints": _source_fingerprints(),
    }


def _prompt_measurements() -> dict[str, Any]:
    registry = get_skill_registry()
    preferences = UserSkillPreferences()
    visible = list(
        visible_skill_manifests(
            registry,
            preferences,
            activation_ctx=None,
        )
    )
    discoverable = [
        manifest for manifest in visible if manifest.id not in ALWAYS_LOADED_SKILL_IDS
    ]
    catalog = format_skill_catalog_markdown(registry, preferences)
    runtime_section = skill_runtime_section(catalog_markdown=catalog)
    fixed_system_prompt = build_unified_system_prompt(
        skill_runtime_section=runtime_section
    )
    representative_runtime_section = skill_runtime_section(
        catalog_markdown=catalog,
        recommended_ids=["travel-budget"],
    )
    representative_system_prompt = build_unified_system_prompt(
        skill_runtime_section=representative_runtime_section
    )
    if not _native_loop_source():
        build_classifier_prompt = _runtime_symbol(
            (
                (
                    "vestry.orchestrator.langgraph.skill_discovery",
                    "_build_user_prompt",
                ),
            )
        )
        classifier_prompt = build_classifier_prompt(
            CLASSIFIER_QUERY,
            discoverable,
            max_recommendations=3,
        )
        classifier_source = "legacy_skill_discovery"
    else:
        build_classifier_prompt = _runtime_symbol(
            (("vestry.runtime.loop.prefetch", "_catalog_prompt"),)
        )
        classifier_prompt = build_classifier_prompt(CLASSIFIER_QUERY, discoverable)
        classifier_source = "vestry_loop_turn_prefetch"

    return {
        "scope": (
            "Exact current fixed prompt payloads assembled without a live user, "
            "session history, retrieval results, goals, permissions, account schema, "
            "or user instructions."
        ),
        "chars_are_provider_tokens": False,
        "identity_static_prompt": _text_metrics(UNIFIED_AGENT_SYSTEM_PROMPT),
        "skill_catalog": {
            **_text_metrics(catalog),
            "visible_skill_count": len(visible),
            "discoverable_skill_count": len(discoverable),
            "always_loaded_skill_ids": sorted(ALWAYS_LOADED_SKILL_IDS),
        },
        "skill_runtime_section_default": _text_metrics(runtime_section),
        "fixed_system_prompt_default": _text_metrics(fixed_system_prompt),
        "fixed_system_prompt_representative_recommendation": {
            **_text_metrics(representative_system_prompt),
            "recommended_ids": ["travel-budget"],
        },
        "skill_discovery_classifier_user_prompt": {
            **_text_metrics(classifier_prompt),
            "source": classifier_source,
            "canonical_query": CLASSIFIER_QUERY,
            "candidate_count": len(discoverable),
        },
    }


def _tool_measurements() -> tuple[
    dict[str, Any],
    list[dict[str, Any]],
    ResponseToolRegistry | None,
]:
    registry_source = "production_dependency_provider"
    try:
        registry = get_tool_definition_registry()
    except Exception:
        # An archived source snapshot may lack runtime service configuration.
        # Keep the probe runnable, but mark the construction-only fallback so
        # it can never be confused with the production DI registry.
        dependency = _NoopDependency()
        registry = create_tool_registry(
            dependency,
            dependency,
            proposal_service=dependency,
        )
        registry_source = "construction_only_fallback"
    exposure_counts = Counter(
        tool_def.catalog.exposure for tool_def in registry.tool_defs
    )
    provider_profiles = (
        ("glm", "glm-5.2"),
        ("gemini", "gemini-3.5-flash"),
    )
    pools: dict[str, dict[str, Any]] = {}
    default_glm_tools: list[dict[str, Any]] = []
    default_glm_registry: ResponseToolRegistry | None = None

    def _pool_metrics(pool: Any) -> dict[str, Any]:
        tools = list(pool.rendered_tools)
        per_tool = [
            {
                "name": tool_def.name,
                "chars": _json_metrics(rendered)["chars"],
            }
            for tool_def, rendered in zip(pool.tool_defs, tools, strict=True)
        ]
        return {
            "tool_count": len(tools),
            "serialized": _json_metrics(tools),
            "tool_names": [tool_def.name for tool_def in pool.tool_defs],
            "largest_tools_by_serialized_chars": sorted(
                per_tool,
                key=lambda item: (-item["chars"], item["name"]),
            )[:10],
        }

    for provider, model in provider_profiles:
        request = _tool_pool_request(provider=provider, model=model)
        base_pool = assemble_tool_pool(registry, request)
        handlers = {
            tool_def.name: handler
            for tool_def in registry.tool_defs
            if (handler := tool_def.custom_handler) is not None
        }
        response_registry = ResponseToolRegistry(
            tools=list(base_pool.rendered_tools),
            custom_tool_handlers=handlers,
            tool_defs=registry.tool_defs,
            request_ctx=base_pool.request,
        )
        # Capture both production request scopes. The off variant is the
        # ordinary /chat default and is also used by the direct-route probe.
        web_off_registry = _request_scope_registry(response_registry, web=False)
        web_on_registry = _request_scope_registry(response_registry, web=True)
        web_off_pool = assemble_tool_pool(registry, web_off_registry.request_ctx)
        web_on_pool = assemble_tool_pool(registry, web_on_registry.request_ctx)
        tools = list(web_off_pool.rendered_tools)
        if provider == "glm":
            default_glm_tools = tools
            default_glm_registry = web_off_registry
        pools[provider] = {
            "model": model,
            "native_web_search_off": _pool_metrics(web_off_pool),
            "native_web_search_on": _pool_metrics(web_on_pool),
        }

    return (
        {
            "scope": "Exact current request-scoped rendered tool schemas.",
            "chars_are_provider_tokens": False,
            "registry_source": registry_source,
            "registered_tool_def_count": len(registry.tool_defs),
            "catalog_revision": registry.catalog_revision,
            "exposure_counts": dict(sorted(exposure_counts.items())),
            "provider_pools": pools,
        },
        default_glm_tools,
        default_glm_registry,
    )


class _CaptureResponsesClient:
    def __init__(self) -> None:
        self.create_calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any):
        self.create_calls.append(kwargs)

        async def _stream():
            yield ResponseTextDelta(text="synthetic response")
            yield ResponseCompleted(
                response_id="synthetic-response",
                usage={},
                sources=[],
            )

        return _stream()


def _captured_request_metrics(
    *,
    client: _CaptureResponsesClient,
    tools: list[dict[str, Any]],
    expected_tools: list[dict[str, Any]],
    opening_route: Literal["agentic", "direct"],
    event_types: Counter[str],
    capture_path: str,
) -> dict[str, Any]:
    if len(client.create_calls) != 1:
        raise RuntimeError(
            f"Expected one synthetic provider request, got {len(client.create_calls)}"
        )
    request = client.create_calls[0]
    request_tools = request.get("tools")
    normalized_request_tools = list(request_tools or ())
    if normalized_request_tools != expected_tools:
        raise RuntimeError(
            f"{_source_arm()} {opening_route} request changed its admitted "
            "tool payload before the provider boundary"
        )
    return {
        "opening_route": opening_route,
        "capture_path": capture_path,
        "synthetic_client_create_call_count": len(client.create_calls),
        "tools_field_present": request_tools is not None,
        "tool_schema_count": len(normalized_request_tools),
        "tool_schema_serialized": _json_metrics(normalized_request_tools),
        "tools_equal_input_catalog": normalized_request_tools == tools,
        "tools_equal_admitted_catalog": normalized_request_tools == expected_tools,
        "admitted_tool_schema_count": len(expected_tools),
        "emitted_runtime_event_types": dict(sorted(event_types.items())),
    }


async def _capture_legacy_route_request(
    tools: list[dict[str, Any]],
    *,
    opening_route: Literal["agentic", "direct"],
) -> dict[str, Any]:
    if _source_arm() != "legacy_stategraph":
        raise RuntimeError("legacy route capture requested for native source")
    client = _CaptureResponsesClient()
    event_types: Counter[str] = Counter()
    loop_class = _legacy_model_loop_class()
    async for event in loop_class(client=client).run(
        model="glm-5.2",
        input=[{"role": "user", "content": "hi"}],
        tools=tools,
        metadata={"provider": "glm", "run_id": f"synthetic-{opening_route}"},
        opening_route=opening_route,
    ):
        event_types[type(event).__name__] += 1
    return _captured_request_metrics(
        client=client,
        tools=tools,
        expected_tools=tools,
        opening_route=opening_route,
        event_types=event_types,
        capture_path="archived ResponsesAgentLoop.run",
    )


async def _capture_native_route_request(
    tools: list[dict[str, Any]],
    registry: ResponseToolRegistry,
    *,
    opening_route: Literal["agentic", "direct"],
    query: str | None = None,
    expected_tools: list[dict[str, Any]] | None = None,
    capture_path: str = "AgentTurnExecutor.__call__",
) -> dict[str, Any]:
    """Capture the real AgentTurnExecutor admission boundary without I/O."""

    if _source_arm() != "native_vestry_loop":
        raise RuntimeError("native route capture requested for legacy source")
    execution = importlib.import_module("vestry.runtime.loop.execution")
    event_stream = importlib.import_module("vestry.runtime.loop.event_stream")
    models = importlib.import_module("vestry.runtime.loop.models")
    provider_contracts = importlib.import_module(
        "vestry.runtime.providers.contracts"
    )

    client = _CaptureResponsesClient()
    provider = provider_contracts.ResolvedProvider(
        name=provider_contracts.ProviderName.GLM,
        model="glm-5.2",
        client=client,
        capabilities=provider_contracts.ProviderCapabilities(
            supports_request_metadata=True,
            supports_reasoning_encryption=False,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )
    run_id = f"synthetic-{opening_route}"
    emitter = event_stream.RunEventEmitter(run_id=run_id)
    route = (
        models.TurnRoute.DIRECT
        if opening_route == "direct"
        else models.TurnRoute.AGENTIC
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=registry,
        system_prompt_builder=lambda **_: "Synthetic offline system prompt.",
    )
    try:
        await executor(
            models.TurnExecutionContext(
                request=models.TurnRequest(
                    run_id=run_id,
                    query=(
                        query
                        if query is not None
                        else (
                            "hi"
                            if opening_route == "direct"
                            else "review my budget"
                        )
                    ),
                    provider=provider_contracts.ProviderName.GLM,
                    session_id="synthetic-native-session",
                ),
                provider=provider,
                emitter=emitter,
                route=route,
            )
        )
    finally:
        await emitter.close()

    event_types = Counter(type(event).__name__ for event in emitter.events)
    admitted_tools = (
        expected_tools
        if expected_tools is not None
        else ([] if opening_route == "direct" else tools)
    )
    return _captured_request_metrics(
        client=client,
        tools=tools,
        expected_tools=admitted_tools,
        opening_route=opening_route,
        event_types=event_types,
        capture_path=capture_path,
    )


async def _direct_route_measurements(
    tools: list[dict[str, Any]],
    registry: ResponseToolRegistry | None,
) -> dict[str, Any]:
    if _native_loop_source():
        if registry is None:
            raise RuntimeError("native route capture requires the actual registry")
        direct = await _capture_native_route_request(
            tools,
            registry,
            opening_route="direct",
        )
        agentic = await _capture_native_route_request(
            tools,
            registry,
            opening_route="agentic",
        )
        explicit_names = {
            "quant_get_balance",
            "tool_result_fetch",
            "tool_search",
            "use_tool",
        }
        explicit_tools = [
            tool for tool in tools if tool.get("name") in explicit_names
        ]
        explicit_admission = await _capture_native_route_request(
            tools,
            registry,
            opening_route="agentic",
            query=(
                "Only call quant_get_balance(include_breakdown=false); do not "
                "call another tool."
            ),
            expected_tools=explicit_tools,
            capture_path="AgentTurnExecutor explicit capability admission",
        )
        if direct["tool_schema_count"] != 0:
            raise RuntimeError("native direct request must admit zero tool schemas")
        if agentic["tool_schema_count"] != len(tools):
            raise RuntimeError(
                "native agentic control must admit the actual request catalog"
            )
    else:
        direct = await _capture_legacy_route_request(
            tools,
            opening_route="direct",
        )
        agentic = await _capture_legacy_route_request(
            tools,
            opening_route="agentic",
        )
        explicit_admission = None
    return {
        "scope": (
            "The generation-appropriate model/tool loop request boundary was "
            "captured with an in-memory transport. Native direct turns receive "
            "the executor's empty admitted registry. No provider was called."
        ),
        "live_provider_called": False,
        "usage_or_cost_measured": False,
        "direct": direct,
        "agentic_control": agentic,
        "explicit_tool_admission": explicit_admission,
        "direct_and_agentic_tool_payloads_equal": (
            direct["tool_schema_serialized"]["sha256"]
            == agentic["tool_schema_serialized"]["sha256"]
        ),
        "native_loop_source": _native_loop_source(),
        "source_arm": _source_arm(),
        "native_admission_invariants": (
            {
                "direct_tool_schema_count_expected": 0,
                "agentic_tool_schema_count_expected": len(tools),
                "passed": True,
            }
            if _native_loop_source()
            else None
        ),
    }


def _make_stream_node(
    index: int,
) -> Callable[[_StreamBenchState], Awaitable[dict[str, Any]]]:
    async def _node(state: _StreamBenchState) -> dict[str, Any]:
        sequence = len(state.get("events", ()))
        phase = f"phase_{index}"
        return {
            "events": [
                {
                    "event": "phase",
                    "run_id": "synthetic-stategraph-run",
                    "sequence": sequence,
                    "node": phase,
                    "phase": phase,
                    "status": "completed",
                }
            ],
            "step": index + 1,
        }

    return _node


def _compile_stream_benchmark(phase_count: int):
    graph_module = importlib.import_module("langgraph.graph")
    StateGraph = graph_module.StateGraph
    START = graph_module.START
    END = graph_module.END
    graph = StateGraph(_StreamBenchState)
    nodes: list[Callable[[_StreamBenchState], Awaitable[dict[str, Any]]]] = []
    names = [f"phase_{index}" for index in range(phase_count)]
    for index, name in enumerate(names):
        node = _make_stream_node(index)
        nodes.append(node)
        graph.add_node(name, node)
    graph.add_edge(START, names[0])
    for current, following in pairwise(names):
        graph.add_edge(current, following)
    graph.add_edge(names[-1], END)
    return graph.compile(), tuple(nodes)


async def _run_direct_stream_control(
    nodes: tuple[Callable[[_StreamBenchState], Awaitable[dict[str, Any]]], ...],
) -> tuple[int, int]:
    state: _StreamBenchState = {"events": [], "step": 0}
    for node in nodes:
        update = await node(state)
        state = {
            "events": [*state["events"], *update["events"]],
            "step": int(update["step"]),
        }
    return 0, len(state["events"])


async def _run_stategraph_stream(
    compiled: Any,
    *,
    validate_snapshots: bool,
    graph_runtime_service: Any,
) -> tuple[int, int]:
    snapshot_count = 0
    final_event_count = 0
    initial: _StreamBenchState = {"events": [], "step": 0}
    async for mode, chunk in compiled.astream(
        initial,
        stream_mode=["values", "custom"],
    ):
        if mode != "values" or not isinstance(chunk, dict):
            continue
        snapshot_count += 1
        if validate_snapshots:
            events = graph_runtime_service._coerce_events(
                chunk.get("events"),
                fallback=(),
            )
            final_event_count = len(events)
        else:
            final_event_count = len(chunk.get("events") or ())
    return snapshot_count, final_event_count


def _percentile(values: list[int], quantile: float) -> float:
    ordered = sorted(values)
    rank = (len(ordered) - 1) * quantile
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _duration_summary(samples_ns: list[int]) -> dict[str, Any]:
    if not samples_ns:
        raise ValueError("duration summary requires samples")

    def ms(value: float) -> float:
        return round(value / 1_000_000, 6)

    return {
        "count": len(samples_ns),
        "min_ms": ms(min(samples_ns)),
        "mean_ms": ms(statistics.fmean(samples_ns)),
        "p50_ms": ms(statistics.median(samples_ns)),
        "p90_ms": ms(_percentile(samples_ns, 0.90)),
        "p95_ms": ms(_percentile(samples_ns, 0.95)),
        "max_ms": ms(max(samples_ns)),
        "stdev_ms": ms(statistics.pstdev(samples_ns)),
    }


async def _time_call(
    runner: Callable[[], Awaitable[tuple[int, int]]],
) -> tuple[int, tuple[int, int]]:
    started = time.perf_counter_ns()
    result = await runner()
    return time.perf_counter_ns() - started, result


def _build_native_loop_control() -> tuple[Any, Any, Any, Any]:
    """Build a provider/DB-free native turn using the production contracts."""

    if _source_arm() != "native_vestry_loop":
        raise RuntimeError("native loop control requested for a legacy source arm")

    attribution = importlib.import_module("vestry.attribution")
    contracts = importlib.import_module("vestry.runtime.contracts")
    engine = importlib.import_module("vestry.runtime.loop.engine")
    event_stream = importlib.import_module("vestry.runtime.loop.event_stream")
    models = importlib.import_module("vestry.runtime.loop.models")
    provider_contracts = importlib.import_module(
        "vestry.runtime.providers.contracts"
    )

    run_id = "synthetic-native-loop-control"
    session_id = "synthetic-native-session"
    snapshot = attribution.AttributionRun.open(
        run_id=run_id,
        session_id=session_id,
    ).freeze()
    answer = attribution.AnswerAttributor.compile(
        raw_markdown="你好, 我在。",
        evidence=snapshot,
    )

    class _OfflineClient:
        enabled = True

        async def create(self, **_: Any) -> Any:
            raise AssertionError("closed-set direct routing called a provider")

        async def close(self) -> None:
            return None

        async def prewarm_transport(self) -> None:
            return None

    resolved_provider = provider_contracts.ResolvedProvider(
        name=provider_contracts.ProviderName.GLM,
        model="synthetic-offline-model",
        client=_OfflineClient(),
        capabilities=provider_contracts.ProviderCapabilities(
            supports_request_metadata=True,
            supports_reasoning_encryption=False,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )

    class _OfflineProviderRegistry:
        def resolve(self, **_: Any) -> Any:
            return resolved_provider

        async def close(self) -> None:
            return None

    class _UnexpectedRetrieval:
        async def __call__(self, _: Any) -> Any:
            raise AssertionError("native direct control performed retrieval")

    class _OfflineAgent:
        async def __call__(self, _: Any) -> Any:
            return models.AgentOutcome(
                draft_markdown="你好, 我在。",
                draft_visibility="user",
                attribution_snapshot=snapshot,
            )

    class _OfflineVerifier:
        async def __call__(self, _: Any, __: Any) -> Any:
            return models.VerificationOutcome(
                answer=answer,
                record=models.VerificationRecord(
                    status="passed",
                    summary="Synthetic deterministic validation passed.",
                    graph_hash=answer.attribution.graph_hash,
                ),
            )

    loop = engine.VestryLoop(
        services=models.VestryLoopServices(
            retrieval=_UnexpectedRetrieval(),
            agent=_OfflineAgent(),
            verification=_OfflineVerifier(),
        ),
        provider_registry=_OfflineProviderRegistry(),
    )
    request = models.TurnRequest(
        run_id=run_id,
        query="你好!",
        provider=provider_contracts.ProviderName.GLM,
        session_id=session_id,
        metadata={"benchmark": "offline_native_control"},
    )
    return loop, request, models, (event_stream, contracts)


async def _native_turn_request_control(models: Any) -> tuple[int, int]:
    request = models.TurnRequest(
        run_id="synthetic-turn-contract",
        query="你好!",
        provider="glm",
        session_id="synthetic-native-session",
        metadata={"nested": {"value": 1}},
    )
    return 1, len(request.metadata)


async def _native_event_emitter_control(
    *,
    phase_count: int,
    event_stream: Any,
    contracts: Any,
) -> tuple[int, int]:
    emitter = event_stream.RunEventEmitter(run_id="synthetic-emitter-control")
    emitter.emit(
        contracts.RunStartedEvent,
        node="turn",
        input="synthetic offline control",
        thread_id="synthetic-native-session",
    )
    for index in range(phase_count):
        emitter.emit(
            contracts.WorkActivityEvent,
            node="benchmark",
            item_id=f"synthetic-activity-{index}",
            activity_key="preparing",
            status="started",
        )
    await emitter.close()
    sequences = [event.sequence for event in emitter.events]
    if sequences != list(range(len(sequences))):
        raise RuntimeError("RunEventEmitter produced a non-contiguous sequence")
    return sequences[0], len(sequences)


async def _native_vestry_loop_control(loop: Any, request: Any) -> tuple[int, int]:
    outcome = await loop.invoke(request)
    sequences = [event.sequence for event in outcome.events]
    if sequences != list(range(len(sequences))):
        raise RuntimeError("VestryLoop produced a non-contiguous event sequence")
    if getattr(outcome.status, "value", outcome.status) != "completed":
        raise RuntimeError("native offline VestryLoop control did not complete")
    return sequences[0], len(sequences)


async def _native_loop_measurements(
    *,
    iterations: int,
    warmups: int,
    phase_count: int,
) -> dict[str, Any]:
    loop, request, models, native_modules = _build_native_loop_control()
    event_stream, contracts = native_modules
    runners: dict[str, Callable[[], Awaitable[tuple[int, int]]]] = {
        "turn_request_contract": lambda: _native_turn_request_control(models),
        "run_event_emitter": lambda: _native_event_emitter_control(
            phase_count=phase_count,
            event_stream=event_stream,
            contracts=contracts,
        ),
        "vestry_loop_direct_local": lambda: _native_vestry_loop_control(
            loop,
            request,
        ),
    }
    result_fields = {
        "turn_request_contract": (
            "constructed_request_count",
            "frozen_metadata_key_count",
        ),
        "run_event_emitter": ("first_sequence", "event_count"),
        "vestry_loop_direct_local": ("first_sequence", "event_count"),
    }
    names = tuple(runners)
    try:
        for index in range(warmups):
            rotated = names[index % len(names) :] + names[: index % len(names)]
            for name in rotated:
                await runners[name]()

        samples: dict[str, list[int]] = {name: [] for name in names}
        results: dict[str, list[tuple[int, int]]] = {name: [] for name in names}
        for index in range(iterations):
            rotated = names[index % len(names) :] + names[: index % len(names)]
            for name in rotated:
                elapsed_ns, result = await _time_call(runners[name])
                samples[name].append(elapsed_ns)
                results[name].append(result)
    finally:
        await loop.close()

    return {
        "source_arm": "native_vestry_loop",
        "scope": (
            "Synthetic in-process timing of native immutable TurnRequest "
            "construction, canonical RunEventEmitter validation/ordering, and "
            "one complete closed-set direct VestryLoop turn. The provider and "
            "retrieval services are fail-if-called controls."
        ),
        "is_end_to_end_latency": False,
        "network_calls": 0,
        "database_calls": 0,
        "phase_count": phase_count,
        "iterations": iterations,
        "warmups": warmups,
        "measurement_order": "rotated each iteration to reduce order bias",
        "modes": {
            name: {
                "duration": _duration_summary(samples[name]),
                "observed_results": [
                    dict(zip(result_fields[name], (first, second), strict=True))
                    for first, second in sorted(set(results[name]))
                ],
            }
            for name in names
        },
        "interpretation_guardrail": (
            "These local timings prove the native control path is executable; "
            "they are not provider latency and cannot establish a 5-20% gain."
        ),
    }


async def _stategraph_stream_measurements(
    *,
    iterations: int,
    warmups: int,
    phase_count: int,
) -> dict[str, Any]:
    if _source_arm() != "legacy_stategraph":
        raise RuntimeError("StateGraph timing is restricted to the legacy arm")
    # Historical replay only. This branch is unreachable for native source.
    graph_runtime_service = _runtime_symbol(
        (("vestry.runtime.graph_service", "GraphRuntimeService"),)
    )
    compiled, nodes = _compile_stream_benchmark(phase_count)
    runners: dict[str, Callable[[], Awaitable[tuple[int, int]]]] = {
        "direct_async_control": lambda: _run_direct_stream_control(nodes),
        "stategraph_values_raw": lambda: _run_stategraph_stream(
            compiled,
            validate_snapshots=False,
            graph_runtime_service=graph_runtime_service,
        ),
        "stategraph_values_current_validation": lambda: _run_stategraph_stream(
            compiled,
            validate_snapshots=True,
            graph_runtime_service=graph_runtime_service,
        ),
    }
    names = tuple(runners)

    for index in range(warmups):
        rotated = names[index % len(names) :] + names[: index % len(names)]
        for name in rotated:
            await runners[name]()

    samples: dict[str, list[int]] = {name: [] for name in names}
    results: dict[str, list[tuple[int, int]]] = {name: [] for name in names}
    for index in range(iterations):
        rotated = names[index % len(names) :] + names[: index % len(names)]
        for name in rotated:
            elapsed_ns, result = await _time_call(runners[name])
            samples[name].append(elapsed_ns)
            results[name].append(result)

    raw_overhead = [
        raw - direct
        for raw, direct in zip(
            samples["stategraph_values_raw"],
            samples["direct_async_control"],
            strict=True,
        )
    ]
    current_overhead = [
        current - direct
        for current, direct in zip(
            samples["stategraph_values_current_validation"],
            samples["direct_async_control"],
            strict=True,
        )
    ]
    validation_increment = [
        current - raw
        for current, raw in zip(
            samples["stategraph_values_current_validation"],
            samples["stategraph_values_raw"],
            strict=True,
        )
    ]

    return {
        "source_arm": "legacy_stategraph",
        "scope": (
            "Synthetic in-process CPU/wall-clock characterization of a compiled "
            "sequential StateGraph streamed with production stream modes. It "
            "contains no provider, retrieval, tool, persistence, or WebSocket work."
        ),
        "legacy_stategraph_available": True,
        "is_end_to_end_latency": False,
        "phase_count": phase_count,
        "iterations": iterations,
        "warmups": warmups,
        "measurement_order": "rotated each iteration to reduce order bias",
        "modes": {
            name: {
                "duration": _duration_summary(samples[name]),
                "observed_snapshot_counts": sorted(
                    {snapshot_count for snapshot_count, _ in results[name]}
                ),
                "observed_final_event_counts": sorted(
                    {event_count for _, event_count in results[name]}
                ),
            }
            for name in names
        },
        "paired_overhead": {
            "stategraph_raw_minus_direct": _duration_summary(raw_overhead),
            "current_stream_path_minus_direct": _duration_summary(current_overhead),
            "current_snapshot_validation_minus_stategraph_raw": _duration_summary(
                validation_increment
            ),
        },
        "interpretation_guardrail": (
            "These milliseconds explain framework-local overhead only and must not "
            "be presented as provider latency or as evidence of a 5-20% live gain."
        ),
    }


async def _build_report(args: argparse.Namespace) -> dict[str, Any]:
    source_arm = _source_arm()
    tool_measurements, default_glm_tools, default_glm_registry = (
        _tool_measurements()
    )
    if source_arm == "native_vestry_loop":
        runtime_control = await _native_loop_measurements(
            iterations=args.iterations,
            warmups=args.warmups,
            phase_count=args.phase_count,
        )
    else:
        runtime_control = await _stategraph_stream_measurements(
            iterations=args.iterations,
            warmups=args.warmups,
            phase_count=args.phase_count,
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "benchmark_name": f"vestry-loop-offline-{source_arm}",
        "source_arm": source_arm,
        "claims_boundary": {
            "synthetic_only": True,
            "network_calls": 0,
            "database_calls": 0,
            "live_provider_calls": 0,
            "real_provider_usage_measured": False,
            "real_cost_measured": False,
            "end_to_end_latency_measured": False,
            "prohibited_claim": (
                "Do not use this artifact alone to claim a 5-20% cost or latency "
                "improvement. Pair it with the live baseline in README.md."
            ),
        },
        "environment": _environment(),
        "parameters": {
            "iterations": args.iterations,
            "warmups": args.warmups,
            "phase_count": args.phase_count,
        },
        "measurements": {
            "prompt_payloads": _prompt_measurements(),
            "tool_catalog": tool_measurements,
            "direct_route_provider_request": await _direct_route_measurements(
                default_glm_tools,
                default_glm_registry,
            ),
            "runtime_control": runtime_control,
        },
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture one source-selected offline Vestry runtime arm."
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=DEFAULT_ITERATIONS,
        help=f"Measured repetitions per stream mode (default: {DEFAULT_ITERATIONS}).",
    )
    parser.add_argument(
        "--warmups",
        type=int,
        default=DEFAULT_WARMUPS,
        help=f"Warm-up repetitions per stream mode (default: {DEFAULT_WARMUPS}).",
    )
    parser.add_argument(
        "--phase-count",
        type=int,
        default=DEFAULT_PHASE_COUNT,
        help=f"Sequential synthetic graph phases (default: {DEFAULT_PHASE_COUNT}).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write JSON to this path; stdout is used when omitted.",
    )
    parser.add_argument("--indent", type=int, default=2)
    args = parser.parse_args()
    if args.iterations < 5:
        parser.error("--iterations must be at least 5")
    if args.warmups < 0:
        parser.error("--warmups must be non-negative")
    if not 1 <= args.phase_count <= 64:
        parser.error("--phase-count must be between 1 and 64")
    return args


def main() -> int:
    args = _parse_args()
    report = asyncio.run(_build_report(args))
    rendered = json.dumps(
        report,
        ensure_ascii=False,
        indent=args.indent,
        sort_keys=True,
    )
    if args.output is None:
        print(rendered)
        return 0
    output = args.output
    if not output.is_absolute():
        output = REPO_ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
