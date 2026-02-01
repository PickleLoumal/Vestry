"""
Minimal MCP-style server interfaces for in-process tool calls.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import Any, Callable, Literal, Protocol

from pydantic import BaseModel, Field


class ToolSpec(BaseModel):
    """Tool metadata exposed via tools/list."""

    name: str
    description: str
    server: str
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] | None = None
    tags: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)


class ToolCall(BaseModel):
    """Tool invocation request."""

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """Tool invocation response."""

    name: str
    ok: bool
    output: Any | None = None
    error: str | None = None


class BaseMcpServer(Protocol):
    """Minimal MCP server interface."""

    server_name: str

    @abstractmethod
    def list_tools(self) -> list[ToolSpec]:
        """Return available tools."""
        ...

    @abstractmethod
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
        Invoke a tool by name.

        Args:
            tool_name: Name of the tool to invoke
            arguments: Tool arguments
            on_event: Optional callback for streaming fine-grained events.
                      Signature: (agent, action, phase, metadata) -> None
        """
        ...
