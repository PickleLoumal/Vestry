"""ContextVar exposing ToolRuntimeState during tool execution (scheduler)."""

from __future__ import annotations

from contextvars import ContextVar

from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

_active_tool_runtime_state: ContextVar[ToolRuntimeState | None] = ContextVar(
    "active_tool_runtime_state",
    default=None,
)


def set_active_tool_runtime_state(state: ToolRuntimeState | None):
    return _active_tool_runtime_state.set(state)


def reset_active_tool_runtime_state(token) -> None:
    _active_tool_runtime_state.reset(token)


def get_active_tool_runtime_state() -> ToolRuntimeState | None:
    return _active_tool_runtime_state.get()
