"""
x.ai Agent Client.

Wraps the official xai-sdk for Agent Tools integration.
Uses streaming mode (chat.stream()) as recommended by x.ai documentation.

Features:
- Web Search: General internet search via web_search() tool
- X Search: Twitter/X real-time search via x_search() tool
- Inline Citations: Structured references with [[N]](url) format
- Agentic Execution: Multi-turn autonomous task completion
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from vestry.config import settings
from vestry.infrastructure.ai_usage import record_ai_usage
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key

logger = get_logger(__name__)


@dataclass
class XAIToolCall:
    """Represents a single tool call from the agent."""

    id: str
    function_name: str
    arguments: str


@dataclass
class XAISearchResult:
    """Result from x.ai agent search operation."""

    content: str
    citations: list[str] = field(default_factory=list)
    inline_citations: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[XAIToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    server_side_tool_usage: dict[str, int] = field(default_factory=dict)
    cost_usd_ticks: int | None = None


@dataclass
class AgentProgress:
    """Progress update during agentic execution."""

    turn: int
    tool_calls: list[XAIToolCall]
    reasoning_tokens: int
    is_final: bool = False
    content: str = ""


@dataclass
class AgentResult:
    """Complete result from agentic execution."""

    content: str
    citations: list[str] = field(default_factory=list)
    inline_citations: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[XAIToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    server_side_tool_usage: dict[str, int] = field(default_factory=dict)
    turns_used: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    cost_usd_ticks: int | None = None


def _response_cost_usd_ticks(response: Any) -> int | None:
    usage = getattr(response, "usage", None)
    raw_ticks = getattr(usage, "cost_in_usd_ticks", None)
    if raw_ticks is not None and not isinstance(raw_ticks, bool):
        try:
            return max(0, int(raw_ticks))
        except (TypeError, ValueError):
            pass

    raw_usd = getattr(response, "cost_usd", None)
    if raw_usd is None or isinstance(raw_usd, bool):
        return None
    try:
        ticks = Decimal(str(raw_usd)) * Decimal("10000000000")
    except (InvalidOperation, ValueError):
        return None
    return max(0, int(ticks.to_integral_value(rounding=ROUND_HALF_UP)))


class XAIAgentClient:
    """
    x.ai Agent Client using official SDK.

    Uses streaming mode (chat.stream()) for optimal performance.
    Supports web_search, x_search, and code_execution tools.

    Usage:
        client = XAIAgentClient()
        result = await client.search_with_agent("Bitcoin price prediction")
        print(result.content)
        print(result.citations)
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
    ):
        """
        Initialize x.ai Agent Client.

        Args:
            api_key: x.ai API key. Falls back to XAI_API_KEY env var.
            model: Model to use. Falls back to settings.xai_model.
        """
        self._explicit_api_key = api_key
        self.model = model or settings.xai_model
        self._client = None

        if not self.api_key:
            logger.warning(
                "xai_client_init_no_key",
                msg="XAI_API_KEY not configured. x.ai Agent Tools will be unavailable.",
            )

    @property
    def api_key(self) -> str | None:
        return resolve_provider_api_key(
            "xai",
            explicit=self._explicit_api_key,
            deployment_fallback=os.getenv("XAI_API_KEY") or settings.xai_api_key,
        )

    @property
    def client(self):
        """Lazy-load the xai-sdk Client."""
        if self._client is None:
            try:
                from xai_sdk import Client

                self._client = Client(api_key=self.api_key)
                logger.info(
                    "xai_client_initialized",
                    model=self.model,
                )
            except ImportError:
                logger.error(
                    "xai_sdk_import_error",
                    msg="xai-sdk not installed. Run: pip install xai-sdk>=1.5.0",
                )
                raise
        return self._client

    async def search_with_agent(
        self,
        query: str,
        max_turns: int | None = None,
        enable_citations: bool = True,
    ) -> XAISearchResult:
        """
        Execute a web search using x.ai agent with web_search tool.

        Uses streaming mode (chat.stream()) as recommended by x.ai docs.

        Args:
            query: Search query.
            max_turns: Maximum agent turns. None uses server default.
            enable_citations: Include inline_citations in response.

        Returns:
            XAISearchResult with content, citations, and tool calls.
        """
        from xai_sdk.chat import user
        from xai_sdk.tools import web_search

        # Build include options
        include_opts = []
        if enable_citations:
            include_opts.append("inline_citations")

        # Create chat session
        chat_params = {
            "model": self.model,
            "tools": [web_search()],
        }
        if max_turns is not None:
            chat_params["max_turns"] = max_turns
        if include_opts:
            chat_params["include"] = include_opts

        chat = self.client.chat.create(**chat_params)
        chat.append(user(query))

        logger.info(
            "xai_agent_search_start",
            query=query[:100],
            max_turns=max_turns,
            model=self.model,
        )

        # Run synchronous streaming in thread to avoid blocking event loop
        result = await asyncio.to_thread(self._stream_search, chat, query)

        logger.info(
            "xai_agent_search_complete",
            query=query[:100],
            tool_calls_count=len(result.tool_calls),
            citations_count=len(result.citations),
            inline_citations_count=len(result.inline_citations),
            tokens_used=result.usage.get("completion_tokens", 0),
            server_side_tool_usage=result.server_side_tool_usage,
        )

        await record_ai_usage(
            provider="xai",
            model=self.model,
            usage=result.usage,
            cost_usd_ticks=result.cost_usd_ticks,
        )

        return result

    def _stream_search(self, chat: Any, query: str) -> XAISearchResult:
        """Synchronous streaming - runs in thread pool to avoid blocking."""
        final_content = ""
        all_tool_calls = []
        all_inline_citations = []

        for response, chunk in chat.stream():
            # Collect tool calls
            if hasattr(chunk, "tool_calls") and chunk.tool_calls:
                for tool_call in chunk.tool_calls:
                    all_tool_calls.append(
                        XAIToolCall(
                            id=tool_call.id,
                            function_name=tool_call.function.name,
                            arguments=tool_call.function.arguments,
                        )
                    )

            # Collect inline citations in real-time (per x.ai docs)
            if hasattr(chunk, "inline_citations") and chunk.inline_citations:
                for citation in chunk.inline_citations:
                    all_inline_citations.append(self._parse_inline_citation(citation))

            # Collect content
            if chunk.content:
                final_content += chunk.content

        # Extract all citations (URLs encountered during search)
        citations = []
        if hasattr(response, "citations") and response.citations:
            citations = list(response.citations)

        # Extract server_side_tool_usage (successful tool executions - billable)
        server_side_tool_usage = {}
        if hasattr(response, "server_side_tool_usage") and response.server_side_tool_usage:
            server_side_tool_usage = dict(response.server_side_tool_usage)

        # Build usage dict
        usage = {}
        if hasattr(response, "usage") and response.usage:
            usage = {
                "prompt_tokens": response.usage.prompt_tokens or 0,
                "completion_tokens": response.usage.completion_tokens or 0,
                "reasoning_tokens": response.usage.reasoning_tokens or 0,
                "cached_tokens": response.usage.cached_prompt_text_tokens or 0,
            }

        return XAISearchResult(
            content=final_content,
            citations=citations,
            inline_citations=all_inline_citations,
            tool_calls=all_tool_calls,
            usage=usage,
            server_side_tool_usage=server_side_tool_usage,
            cost_usd_ticks=_response_cost_usd_ticks(response),
        )

    async def search_with_social(
        self,
        query: str,
        include_web: bool = True,
        include_x: bool = True,
        max_turns: int | None = None,
    ) -> AgentResult:
        """
        Execute search using both web_search and x_search tools.

        Combines traditional web search with Twitter/X real-time data.

        Args:
            query: Search query.
            include_web: Enable web_search tool.
            include_x: Enable x_search tool (Twitter/X).
            max_turns: Maximum agent turns.

        Returns:
            AgentResult with combined results and metadata.
        """
        from xai_sdk.chat import user
        from xai_sdk.tools import web_search, x_search

        tools = []
        if include_web:
            tools.append(web_search())
        if include_x:
            tools.append(x_search())

        if not tools:
            logger.warning("xai_search_no_tools", msg="No tools enabled for search")
            return AgentResult(content="", citations=[], tool_calls=[])

        chat_params = {
            "model": self.model,
            "tools": tools,
            "include": ["inline_citations"],
        }
        if max_turns is not None:
            chat_params["max_turns"] = max_turns

        chat = self.client.chat.create(**chat_params)
        chat.append(user(query))

        logger.info(
            "xai_social_search_start",
            query=query[:100],
            include_web=include_web,
            include_x=include_x,
        )

        # Run synchronous streaming in thread to avoid blocking event loop
        result = await asyncio.to_thread(self._stream_social, chat)

        logger.info(
            "xai_social_search_complete",
            web_calls=result.metadata.get("web_search_calls", 0),
            x_calls=result.metadata.get("x_search_calls", 0),
            citations_count=len(result.citations),
            inline_citations_count=len(result.inline_citations),
            server_side_tool_usage=result.server_side_tool_usage,
        )

        await record_ai_usage(
            provider="xai",
            model=self.model,
            usage=result.usage,
            cost_usd_ticks=result.cost_usd_ticks,
        )

        return result

    def _stream_social(self, chat: Any) -> AgentResult:
        """Synchronous social streaming - runs in thread pool to avoid blocking."""
        final_content = ""
        all_tool_calls = []
        all_inline_citations = []
        web_calls = []
        x_calls = []

        for response, chunk in chat.stream():
            if hasattr(chunk, "tool_calls") and chunk.tool_calls:
                for tool_call in chunk.tool_calls:
                    tc = XAIToolCall(
                        id=tool_call.id,
                        function_name=tool_call.function.name,
                        arguments=tool_call.function.arguments,
                    )
                    all_tool_calls.append(tc)

                    # Categorize by tool type (per x.ai docs: x_ prefix for X/Twitter tools)
                    if tool_call.function.name.startswith("x_"):
                        x_calls.append(tc)
                    else:
                        web_calls.append(tc)

            # Collect inline citations in real-time
            if hasattr(chunk, "inline_citations") and chunk.inline_citations:
                for citation in chunk.inline_citations:
                    all_inline_citations.append(self._parse_inline_citation(citation))

            if chunk.content:
                final_content += chunk.content

        # Extract all citations
        citations = []
        if hasattr(response, "citations") and response.citations:
            citations = list(response.citations)

        # Extract server_side_tool_usage
        server_side_tool_usage = {}
        if hasattr(response, "server_side_tool_usage") and response.server_side_tool_usage:
            server_side_tool_usage = dict(response.server_side_tool_usage)

        # Build usage
        usage = {}
        if hasattr(response, "usage") and response.usage:
            usage = {
                "prompt_tokens": response.usage.prompt_tokens or 0,
                "completion_tokens": response.usage.completion_tokens or 0,
                "reasoning_tokens": response.usage.reasoning_tokens or 0,
                "cached_tokens": response.usage.cached_prompt_text_tokens or 0,
            }

        return AgentResult(
            content=final_content,
            citations=citations,
            inline_citations=all_inline_citations,
            tool_calls=all_tool_calls,
            usage=usage,
            server_side_tool_usage=server_side_tool_usage,
            turns_used=len(set(tc.id for tc in all_tool_calls)),
            metadata={
                "web_search_calls": len(web_calls),
                "x_search_calls": len(x_calls),
            },
            cost_usd_ticks=_response_cost_usd_ticks(response),
        )

    async def execute_agentic(
        self,
        query: str,
        tools: list[str] | None = None,
        max_turns: int | None = None,
        enable_citations: bool = True,
        on_progress: Callable[[AgentProgress], None] | None = None,
    ) -> AgentResult:
        """
        Execute a full agentic task with multi-turn execution.

        This is the most powerful mode, allowing the agent to autonomously
        research and answer complex questions using multiple tool calls.

        Args:
            query: The research query.
            tools: List of tool names to enable. Defaults to ["web_search", "x_search"].
            max_turns: Maximum agent turns (not tool calls - one turn can have multiple parallel calls).
            enable_citations: Enable inline citations.
            on_progress: Callback for progress updates during execution.

        Returns:
            AgentResult with complete response and metadata.
        """
        from xai_sdk.chat import user
        from xai_sdk.tools import code_execution, web_search, x_search

        # Map tool names to tool objects
        tool_map = {
            "web_search": web_search,
            "x_search": x_search,
            "code_execution": code_execution,
        }

        # Default tools
        if tools is None:
            tools = ["web_search", "x_search"]

        # Build tool list
        tool_objects = []
        for tool_name in tools:
            if tool_name in tool_map:
                tool_objects.append(tool_map[tool_name]())
            else:
                logger.warning("xai_unknown_tool", tool_name=tool_name)

        if not tool_objects:
            logger.warning("xai_agentic_no_tools", msg="No valid tools configured")
            return AgentResult(content="", citations=[], tool_calls=[])

        # Build include options per x.ai docs
        # - "verbose_streaming": Get real-time tool calls and detailed streaming info
        # - "inline_citations": Get inline citations in response (auto-included with tools)
        include_opts = ["verbose_streaming"]
        if enable_citations:
            include_opts.append("inline_citations")

        # Create chat session
        chat_params = {
            "model": self.model,
            "tools": tool_objects,
            "include": include_opts,  # Always include verbose_streaming for agentic mode
        }
        if max_turns is not None:
            chat_params["max_turns"] = max_turns

        chat = self.client.chat.create(**chat_params)
        chat.append(user(query))

        logger.info(
            "xai_agentic_start",
            query=query[:100],
            tools=tools,
            max_turns=max_turns,
        )

        # Run synchronous streaming in thread to avoid blocking event loop
        result = await asyncio.to_thread(self._stream_agentic, chat, on_progress)

        logger.info(
            "xai_agentic_complete",
            query=query[:100],
            tool_calls_count=len(result.tool_calls),
            turns_used=result.turns_used,
            citations_count=len(result.citations),
            inline_citations_count=len(result.inline_citations),
            server_side_tool_usage=result.server_side_tool_usage,
        )

        await record_ai_usage(
            provider="xai",
            model=self.model,
            usage=result.usage,
            cost_usd_ticks=result.cost_usd_ticks,
        )

        # Final progress callback
        if on_progress:
            on_progress(
                AgentProgress(
                    turn=result.turns_used,
                    tool_calls=[],
                    reasoning_tokens=result.usage.get("reasoning_tokens", 0),
                    is_final=True,
                    content=result.content,
                )
            )

        return result

    def _stream_agentic(
        self, chat: Any, on_progress: Callable[[AgentProgress], None] | None
    ) -> AgentResult:
        """Synchronous agentic streaming - runs in thread pool to avoid blocking."""
        final_content = ""
        all_tool_calls = []
        all_inline_citations = []
        current_turn = 0
        last_tool_id = None

        for response, chunk in chat.stream():
            # Track tool calls and turns
            if hasattr(chunk, "tool_calls") and chunk.tool_calls:
                for tool_call in chunk.tool_calls:
                    tc = XAIToolCall(
                        id=tool_call.id,
                        function_name=tool_call.function.name,
                        arguments=tool_call.function.arguments,
                    )
                    all_tool_calls.append(tc)

                    # Estimate turn change (note: one turn can have multiple parallel tool calls)
                    if last_tool_id != tool_call.id:
                        current_turn += 1
                        last_tool_id = tool_call.id

                    # Progress callback (called from thread - safe for most use cases)
                    if on_progress:
                        reasoning_tokens = 0
                        if hasattr(response, "usage") and response.usage:
                            reasoning_tokens = response.usage.reasoning_tokens or 0

                        on_progress(
                            AgentProgress(
                                turn=current_turn,
                                tool_calls=[tc],
                                reasoning_tokens=reasoning_tokens,
                            )
                        )

            # Collect inline citations in real-time
            if hasattr(chunk, "inline_citations") and chunk.inline_citations:
                for citation in chunk.inline_citations:
                    all_inline_citations.append(self._parse_inline_citation(citation))

            if chunk.content:
                final_content += chunk.content

        # Extract all citations
        citations = []
        if hasattr(response, "citations") and response.citations:
            citations = list(response.citations)

        # Extract server_side_tool_usage
        server_side_tool_usage = {}
        if hasattr(response, "server_side_tool_usage") and response.server_side_tool_usage:
            server_side_tool_usage = dict(response.server_side_tool_usage)

        # Build usage
        usage = {}
        if hasattr(response, "usage") and response.usage:
            usage = {
                "prompt_tokens": response.usage.prompt_tokens or 0,
                "completion_tokens": response.usage.completion_tokens or 0,
                "reasoning_tokens": response.usage.reasoning_tokens or 0,
                "cached_tokens": response.usage.cached_prompt_text_tokens or 0,
            }

        # Calculate turns used (unique tool call IDs represent distinct tool invocations)
        unique_tool_ids = set(tc.id for tc in all_tool_calls)
        turns_used = len(unique_tool_ids)

        return AgentResult(
            content=final_content,
            citations=citations,
            inline_citations=all_inline_citations,
            tool_calls=all_tool_calls,
            usage=usage,
            server_side_tool_usage=server_side_tool_usage,
            turns_used=turns_used,
            cost_usd_ticks=_response_cost_usd_ticks(response),
        )

    def _parse_inline_citation(self, citation) -> dict[str, Any]:
        """Parse an inline citation object to dict."""
        result = {
            "id": citation.id if hasattr(citation, "id") else "",
            "start_index": citation.start_index if hasattr(citation, "start_index") else 0,
            "end_index": citation.end_index if hasattr(citation, "end_index") else 0,
            "url": "",
            "source_type": "web",
        }

        # Extract URL based on citation type
        if hasattr(citation, "web_citation") and citation.HasField("web_citation"):
            result["url"] = citation.web_citation.url
            result["source_type"] = "web"
        elif hasattr(citation, "x_citation") and citation.HasField("x_citation"):
            result["url"] = citation.x_citation.url
            result["source_type"] = "x"

        return result

    async def close(self) -> None:
        """Clean up resources."""
        # xai-sdk manages connections automatically
        self._client = None
        logger.debug("xai_client_closed")
