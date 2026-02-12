"""
LangGraph ReAct agent integration for orchestrator.

This module centralizes:
- ReAct agent construction from a tool list
- message assembly with a single orchestrator system prompt
- `astream_events` adaptation to Vestry's existing callback contract

Logging strategy:
- ``logger.info``  → tool lifecycle (start / end / error)
- ``logger.debug`` → graph node transitions (chain start/end), raw event counts
- ``on_event``     → UI streaming callback (unchanged from pre-migration contract)
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from typing import Any, Literal, cast

import json as _json

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt import create_react_agent

from vestry.infrastructure.clients.langchain_llm import get_orchestrator_llm
from vestry.logging import get_logger

logger = get_logger(__name__)

AgentRole = Literal["orchestrator", "scout", "quant", "guardian", "strategist"]
EventPhase = Literal["init", "memory", "tools", "synthesis", "complete"]
OnEventCallback = Callable[[AgentRole, str, EventPhase, dict[str, Any] | None], None]


def build_graph_messages(user_query: str, system_prompt: str) -> list[BaseMessage]:
    """Build chat messages for ReAct agent invocation."""
    return [SystemMessage(content=system_prompt), HumanMessage(content=user_query)]


def build_react_agent(
    all_tools: list[BaseTool],
    llm: Any | None = None,
) -> Any:
    """
    Build a LangGraph ReAct agent with direct tool access.

    All tools are bound directly to the LLM (no RAG retrieval needed for ~30 tools).
    System prompt is applied per-request via ``build_graph_messages``.
    """
    if not all_tools:
        raise ValueError("build_react_agent requires at least one tool")

    seen: set[str] = set()
    duplicate_names: list[str] = []
    for tool in all_tools:
        if tool.name in seen:
            duplicate_names.append(tool.name)
        seen.add(tool.name)

    if duplicate_names:
        raise ValueError(
            "Duplicate tool names are not allowed: "
            + ", ".join(sorted(set(duplicate_names)))
        )

    llm_instance = llm or get_orchestrator_llm()
    graph = create_react_agent(llm_instance, all_tools)

    logger.info(
        "react_agent_built",
        tool_count=len(all_tools),
        tool_names=sorted(t.name for t in all_tools),
    )
    return graph


# ── Backward compat alias ────────────────────────────────────────────
build_bigtool_agent = build_react_agent  # type: ignore[assignment]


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


def _normalize_tool_output(output: Any) -> dict[str, Any] | None:
    """Unwrap ToolMessage → parse JSON content → return dict (or None)."""
    if isinstance(output, dict):
        return output
    if isinstance(output, ToolMessage) and isinstance(output.content, str):
        content = output.content.strip()
        if content and content[0] in ("{", "["):
            try:
                parsed = _json.loads(content)
                return parsed if isinstance(parsed, dict) else None
            except _json.JSONDecodeError:
                pass
    return None


def _build_completion_event(
    tool_name: str,
    normalized: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    """Build action string and lightweight metadata for on_tool_end.

    Strategy:
    - Generic: flatten tool output into metadata, skipping heavy keys (``report``)
      so the frontend can extract display data per tool type.
    - Scout-specific: generate "Found N results from M sources" action text and
      compute ``sources_total`` / ``source_urls_total`` (backend concern).
    """
    # Keys whose serialized form is too large for SSE metadata
    _HEAVY_KEYS = {"report", "monthly_paths"}

    meta: dict[str, Any] = {"tool": tool_name}
    if not isinstance(normalized, dict):
        return f"Completed {tool_name}", meta

    # Generic flatten — pass all lightweight fields through to frontend
    for k, v in normalized.items():
        if k not in _HEAVY_KEYS:
            meta[k] = v

    prefix = tool_name.split(".", 1)[-1]

    # ── Scout: enrich action text + source counts (backend concern) ──
    if prefix.startswith("scout_"):
        source_urls = normalized.get("source_urls")
        if isinstance(source_urls, list) and source_urls:
            meta["source_urls_total"] = len(source_urls)
            from urllib.parse import urlparse

            domains: list[str] = []
            seen: set[str] = set()
            for url in source_urls:
                if isinstance(url, str):
                    try:
                        host = urlparse(url).hostname
                        if host:
                            host = host.replace("www.", "")
                            if host not in seen:
                                seen.add(host)
                                domains.append(host)
                    except Exception:
                        pass
            if domains:
                meta["sources"] = domains
                meta["sources_total"] = len(domains)
            return (
                f"Found {len(source_urls)} results from {len(domains)} sources",
                meta,
            )

    return f"Completed {tool_name}", meta


def _extract_tool_error(event: dict[str, Any]) -> str | None:
    data = event.get("data")
    if isinstance(data, dict):
        error = data.get("error")
        if error is not None:
            return str(error)
    error = event.get("error")
    if error is not None:
        return str(error)
    return None


def _extract_chain_name(event: dict[str, Any]) -> str | None:
    """Best-effort extraction of the graph node / chain name."""
    name = event.get("name")
    if isinstance(name, str) and name:
        return name
    tags = event.get("tags")
    if isinstance(tags, list) and tags:
        return str(tags[0])
    return None


async def astream_events_with_adapter(
    graph: Any,
    messages: list[BaseMessage],
    on_event: OnEventCallback | None = None,
    version: str = "v2",
) -> AsyncIterator[dict[str, Any]]:
    """
    Stream graph events and adapt tool events to existing orchestrator callback.

    Logging coverage:
    - ``on_tool_start``  → logger.info + on_event
    - ``on_tool_end``    → logger.info (with elapsed_ms) + on_event
    - ``on_tool_error``  → logger.warning + on_event
    - ``on_chain_start`` → logger.debug (graph node entry)
    - ``on_chain_end``   → logger.debug (graph node exit)

    The returned iterator still yields the raw LangGraph events so callers can
    keep collecting tool outputs directly.
    """
    # Track per-tool start times for elapsed_ms calculation
    _tool_start_times: dict[str, float] = {}
    _event_counter = 0

    async for raw_event in graph.astream_events({"messages": messages}, version=version):
        event = cast(dict[str, Any], raw_event)
        event_name = event.get("event")
        _event_counter += 1

        # ── Tool lifecycle ────────────────────────────────────────────
        if event_name == "on_tool_start":
            tool_name = _extract_tool_name(event)
            if tool_name:
                _tool_start_times[tool_name] = time.perf_counter()
                logger.info(
                    "langgraph_tool_start",
                    tool=tool_name,
                    agent_role=infer_agent_type_from_tool(tool_name),
                )
                if on_event:
                    on_event(
                        infer_agent_type_from_tool(tool_name),
                        f"Calling {tool_name}",
                        "tools",
                        {"tool": tool_name},
                    )

        elif event_name == "on_tool_end":
            tool_name = _extract_tool_name(event)
            if tool_name:
                raw_output = _extract_tool_output(event)
                normalized = _normalize_tool_output(raw_output)
                start_t = _tool_start_times.pop(tool_name, None)
                elapsed_ms = int((time.perf_counter() - start_t) * 1000) if start_t else None

                output_keys = sorted(normalized.keys()) if isinstance(normalized, dict) else None
                logger.info(
                    "langgraph_tool_end",
                    tool=tool_name,
                    agent_role=infer_agent_type_from_tool(tool_name),
                    elapsed_ms=elapsed_ms,
                    output_keys=output_keys,
                )

                # Build frontend-friendly metadata with extracted fields
                action_text, meta = _build_completion_event(tool_name, normalized)

                if on_event:
                    on_event(
                        infer_agent_type_from_tool(tool_name),
                        action_text,
                        "tools",
                        meta,
                    )

        elif event_name == "on_tool_error":
            tool_name = _extract_tool_name(event)
            error_msg = _extract_tool_error(event)
            start_t = _tool_start_times.pop(tool_name or "", None)
            elapsed_ms = int((time.perf_counter() - start_t) * 1000) if start_t else None

            logger.warning(
                "langgraph_tool_error",
                tool=tool_name,
                agent_role=infer_agent_type_from_tool(tool_name) if tool_name else "orchestrator",
                error=error_msg,
                elapsed_ms=elapsed_ms,
            )
            if tool_name and on_event:
                on_event(
                    infer_agent_type_from_tool(tool_name),
                    f"Failed {tool_name}: {error_msg or 'unknown'}",
                    "tools",
                    {"tool": tool_name, "error": error_msg},
                )

        # ── Graph node transitions (debug level) ─────────────────────
        elif event_name == "on_chain_start":
            chain_name = _extract_chain_name(event)
            if chain_name:
                logger.debug(
                    "langgraph_node_enter",
                    node=chain_name,
                )

        elif event_name == "on_chain_end":
            chain_name = _extract_chain_name(event)
            if chain_name:
                logger.debug(
                    "langgraph_node_exit",
                    node=chain_name,
                )

        yield event

    logger.debug("langgraph_stream_complete", total_events=_event_counter)
