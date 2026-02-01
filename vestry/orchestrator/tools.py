"""
Tool router for MCP servers.
"""

from __future__ import annotations

from typing import Any, Callable, Literal

from vestry.logging import get_logger
from vestry.mcp_servers.base import BaseMcpServer, ToolResult, ToolSpec

logger = get_logger(__name__)


class McpToolRouter:
    """Routes tool calls to registered MCP servers."""

    def __init__(self, servers: list[BaseMcpServer]) -> None:
        self._servers = {server.server_name: server for server in servers}
        self._tool_map: dict[str, tuple[BaseMcpServer, ToolSpec]] = {}
        self._build_tool_map()

    def _build_tool_map(self) -> None:
        for server in self._servers.values():
            for spec in server.list_tools():
                # Canonical name: server.tool
                fq_name = f"{server.server_name}.{spec.name}"
                self._tool_map[fq_name] = (server, spec)
                # Also allow unqualified name if unique
                if spec.name not in self._tool_map:
                    self._tool_map[spec.name] = (server, spec)

    def list_tools(self) -> list[ToolSpec]:
        tools: list[ToolSpec] = []
        for server in self._servers.values():
            tools.extend(server.list_tools())
        return tools

    async def call(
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
        Call a tool by name.

        Args:
            tool_name: Fully qualified (server.tool) or short tool name
            arguments: Tool arguments
            on_event: Optional callback for streaming fine-grained events
        """
        if tool_name not in self._tool_map:
            return ToolResult(
                name=tool_name,
                ok=False,
                error=f"Unknown tool: {tool_name}",
            )

        server, spec = self._tool_map[tool_name]
        logger.info(
            "mcp_tool_call",
            tool=spec.name,
            server=server.server_name,
        )
        return await server.call_tool(spec.name, arguments, on_event)
