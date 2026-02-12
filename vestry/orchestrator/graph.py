"""
LangGraph bigtool integration helpers for orchestrator migration.

This module centralizes:
- bigtool ReAct agent construction from a tool registry
- message assembly with a single orchestrator system prompt
- `astream_events` adaptation to Vestry's existing callback contract
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any, Literal, cast

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.store.memory import InMemoryStore
from langgraph_bigtool import create_agent

from vestry.infrastructure.clients.langchain_llm import get_orchestrator_llm
from vestry.logging import get_logger

logger = get_logger(__name__)

AgentRole = Literal["orchestrator", "scout", "quant", "guardian", "strategist"]
EventPhase = Literal["init", "memory", "tools", "synthesis", "complete"]
OnEventCallback = Callable[[AgentRole, str, EventPhase, dict[str, Any] | None], None]


def build_graph_messages(user_query: str, system_prompt: str) -> list[BaseMessage]:
    """Build chat messages for bigtool agent invocation."""
    return [SystemMessage(content=system_prompt), HumanMessage(content=user_query)]


def build_bigtool_agent(
    all_tools: list[BaseTool],
    system_prompt: str,
    llm: Any | None = None,
    store: Any | None = None,
) -> Any:
    """
    Build and compile a langgraph-bigtool agent.

    Notes:
    - `system_prompt` is included in the function signature for orchestrator
      wiring parity and is applied via `build_graph_messages(...)` at runtime.
    - Store defaults to InMemoryStore for local/dev use.
    """
    if not all_tools:
        raise ValueError("build_bigtool_agent requires at least one tool")

    tool_registry: dict[str, BaseTool] = {}
    duplicate_names: list[str] = []
    for tool in all_tools:
        if tool.name in tool_registry:
            duplicate_names.append(tool.name)
            continue
        tool_registry[tool.name] = tool

    if duplicate_names:
        raise ValueError(
            "Duplicate tool names are not allowed: "
            + ", ".join(sorted(set(duplicate_names)))
        )

    llm_instance = llm or get_orchestrator_llm()
    runtime_store = store or InMemoryStore()
    builder = create_agent(llm_instance, tool_registry)

    logger.info(
        "bigtool_agent_built",
        tool_count=len(tool_registry),
        has_system_prompt=bool(system_prompt.strip()),
        store_type=type(runtime_store).__name__,
    )
    return builder.compile(store=runtime_store)


def infer_agent_type_from_tool(tool_name: str) -> AgentRole:
    """Infer event agent role from tool name prefix."""
    normalized = tool_name.split(".", 1)[-1]
    if normalized.startswith("scout_"):
        return "scout"
    if normalized.startswith("quant_") or normalized.startswith("market_"):
        return "quant"
    return "orchestrator"


def _extract_tool_name(event: dict[str, Any]) -> str | None:
    name = event.get("name")
    if isinstance(name, str) and name:
        return name

    metadata = event.get("metadata")
    if isinstance(metadata, dict):
        for key in ("tool_name", "name"):
            candidate = metadata.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate
    return None


def _extract_tool_output(event: dict[str, Any]) -> Any:
    data = event.get("data")
    if not isinstance(data, dict):
        return None
    return data.get("output")


async def astream_events_with_adapter(
    graph: Any,
    messages: list[BaseMessage],
    on_event: OnEventCallback | None = None,
    version: str = "v2",
) -> AsyncIterator[dict[str, Any]]:
    """
    Stream graph events and adapt tool events to existing orchestrator callback.

    The returned iterator still yields the raw LangGraph events so callers can
    keep collecting tool outputs directly.
    """
    async for raw_event in graph.astream_events({"messages": messages}, version=version):
        event = cast(dict[str, Any], raw_event)
        event_name = event.get("event")

        if event_name == "on_tool_start":
            tool_name = _extract_tool_name(event)
            if tool_name and on_event:
                on_event(
                    infer_agent_type_from_tool(tool_name),
                    f"Calling {tool_name}",
                    "tools",
                    {"tool": tool_name},
                )
        elif event_name == "on_tool_end":
            tool_name = _extract_tool_name(event)
            if tool_name and on_event:
                output = _extract_tool_output(event)
                on_event(
                    infer_agent_type_from_tool(tool_name),
                    f"Completed {tool_name}",
                    "tools",
                    {"tool": tool_name, "output": output},
                )

        yield event

