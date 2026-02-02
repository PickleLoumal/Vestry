"""
Strategist MCP server - exposes Strategist Agent capabilities as output formatting tools.

Provides 4 tools corresponding to 4 output modes:
- strategist_tactical_action → TACTICAL_ACTION
- strategist_simulation_matrix → SIMULATION_MATRIX
- strategist_deep_context → DEEP_CONTEXT
- strategist_general_advice → GENERAL_ADVICE
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Literal

from pydantic import BaseModel

from vestry.logging import get_logger
from vestry.mcp_servers.base import ToolResult
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.mcp_servers.strategist.tools import STRATEGIST_TOOL_SPECS
from vestry.presentation.schemas.contracts import ResponseType

if TYPE_CHECKING:
    from vestry.agents.strategist.agent import StrategistAgent

logger = get_logger(__name__)


def _normalize_output(value: Any) -> Any:
    """Normalize output to JSON-serializable dict."""
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__dict__"):
        return value.__dict__
    return value


# Tool name to ResponseType mapping
TOOL_RESPONSE_TYPE_MAP: dict[str, ResponseType] = {
    "strategist_tactical_action": ResponseType.TACTICAL_ACTION,
    "strategist_simulation_matrix": ResponseType.SIMULATION_MATRIX,
    "strategist_deep_context": ResponseType.DEEP_CONTEXT,
    "strategist_general_advice": ResponseType.GENERAL_ADVICE,
}


class StrategistMcpServer:
    """
    Strategist MCP Server - Output formatting tools.

    Provides 4 tools corresponding to 4 output modes:
    - strategist_tactical_action → TACTICAL_ACTION
    - strategist_simulation_matrix → SIMULATION_MATRIX
    - strategist_deep_context → DEEP_CONTEXT
    - strategist_general_advice → GENERAL_ADVICE

    Each tool:
    1. Receives data from Quant/Scout tools
    2. Calls StrategistAgent.synthesize() with the appropriate output_schema
    3. Returns structured StrategistOutput
    """

    server_name = "strategist"

    def __init__(self, strategist_agent: "StrategistAgent | None" = None) -> None:
        if strategist_agent is None:
            # Lazy import to avoid circular dependency
            from vestry.agents.strategist.agent import StrategistAgent

            strategist_agent = StrategistAgent()
        self._strategist = strategist_agent

    def list_tools(self):
        """Return available Strategist tools."""
        return STRATEGIST_TOOL_SPECS

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> ToolResult:
        """
        Call a Strategist tool.

        Args:
            tool_name: One of the 4 strategist_* tools
            arguments: Tool arguments including quant_data, scout_payload, user_query, etc.
            on_event: Optional callback for streaming fine-grained events

        Returns:
            ToolResult with strategist_output and response_type
        """
        response_type = TOOL_RESPONSE_TYPE_MAP.get(tool_name)
        if response_type is None:
            return ToolResult(
                name=tool_name,
                ok=False,
                error=f"Unknown strategist tool: {tool_name}",
            )

        try:
            logger.info(
                "strategist_mcp_call",
                tool=tool_name,
                response_type=response_type.value,
                has_quant=bool(arguments.get("quant_data")),
                has_scout=bool(arguments.get("scout_payload")),
            )

            if on_event:
                on_event("strategist", f"Generating {response_type.value} response", "synthesis", {
                    "response_type": response_type.value,
                })

            cfo_knowledge_raw = arguments.get("cfo_knowledge")
            cfo_knowledge: list[KnowledgeEntry] | None = None
            if isinstance(cfo_knowledge_raw, list):
                cfo_knowledge = []
                for entry in cfo_knowledge_raw:
                    if isinstance(entry, KnowledgeEntry):
                        cfo_knowledge.append(entry)
                    elif isinstance(entry, dict):
                        cfo_knowledge.append(KnowledgeEntry.model_validate(entry))

            result = await self._strategist.synthesize(
                scout=arguments.get("scout_payload"),
                quant=arguments.get("quant_data", {}),
                issues=arguments.get("issues", []),
                user_query=arguments.get("user_query", ""),
                memory_context=arguments.get("memory_context"),
                cfo_knowledge=cfo_knowledge,
            )

            if on_event:
                on_event("strategist", "Response synthesis complete", "synthesis", None)

            return ToolResult(
                name=tool_name,
                ok=True,
                output={
                    "strategist_output": _normalize_output(result),
                    "response_type": response_type.value,
                },
            )

        except Exception as e:
            logger.exception("strategist_mcp_error", tool=tool_name, error=str(e))
            return ToolResult(name=tool_name, ok=False, error=str(e))

    async def close(self) -> None:
        """Clean up resources."""
        await self._strategist.close()
