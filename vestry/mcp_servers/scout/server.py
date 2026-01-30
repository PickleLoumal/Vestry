"""
Scout MCP server - exposes Scout Agent capabilities as tools.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from vestry.logging import get_logger
from vestry.mcp_servers.base import ToolResult
from vestry.mcp_servers.scout.tools import SCOUT_TOOL_SPECS
from vestry.orchestrator.models import ScoutDirectives

if TYPE_CHECKING:
    from vestry.agents.scout import ScoutAgent

logger = get_logger(__name__)


def _normalize_output(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__dict__"):
        return value.__dict__
    return value


class ScoutMcpServer:
    server_name = "scout"

    def __init__(self, scout_agent: "ScoutAgent | None" = None) -> None:
        if scout_agent is None:
            from vestry.agents.scout import ScoutAgent

            scout_agent = ScoutAgent()
        self._scout = scout_agent

    def list_tools(self):
        return SCOUT_TOOL_SPECS

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        try:
            match tool_name:
                case "scout_web_search":
                    directives = ScoutDirectives(
                        should_search=True,
                        search_topic=arguments["query"],
                    )
                    payload = await self._scout.execute(directives)
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(payload))

                case "scout_x_search":
                    directives = ScoutDirectives(
                        should_search=True,
                        search_topic=arguments["query"],
                        use_x_search=True,
                        x_search_focus=arguments.get("x_focus", ""),
                    )
                    payload = await self._scout.execute(directives)
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(payload))

                case "scout_market_snapshot":
                    directives = ScoutDirectives(
                        should_search=False,
                        search_topic="",
                        target_tickers=arguments["tickers"],
                    )
                    payload = await self._scout.execute(directives)
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(payload))

                case "scout_macro_data":
                    directives = ScoutDirectives(
                        should_search=False,
                        search_topic="",
                        fetch_macro=True,
                    )
                    payload = await self._scout.execute(directives)
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(payload))

                case "scout_full_intelligence":
                    query = arguments.get("query", "")
                    should_search = arguments.get("should_search")
                    if should_search is None:
                        should_search = bool(query)

                    directives = ScoutDirectives(
                        should_search=should_search,
                        search_topic=query,
                        target_tickers=arguments.get("tickers", []),
                        fetch_macro=arguments.get("fetch_macro", False),
                        use_x_search=arguments.get("use_x_search", False),
                        x_search_focus=arguments.get("x_focus", ""),
                        use_agentic_mode=arguments.get("use_agentic_mode", False),
                        max_turns=arguments.get("max_turns", 5),
                    )
                    payload = await self._scout.execute(directives)
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(payload))

                case _:
                    return ToolResult(
                        name=tool_name,
                        ok=False,
                        error=f"Unknown tool: {tool_name}",
                    )

        except Exception as exc:
            logger.exception("scout_mcp_tool_failed", tool=tool_name, error=str(exc))
            return ToolResult(name=tool_name, ok=False, error=str(exc))
