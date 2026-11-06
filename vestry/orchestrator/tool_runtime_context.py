"""Run-owned ContextVars available during one physical tool execution."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass

from vestry.orchestrator.tool_runtime_state import ToolRuntimeState


@dataclass(frozen=True, slots=True)
class ToolInvocationContext:
    """Trusted invocation identity installed by the canonical runtime wrapper."""

    actor_id: str | None
    user_id: str | None
    session_id: str | None
    run_id: str | None
    canonical_call_id: str
    provider_call_id: str
    provider_turn: int
    tool_ref: str
    tool_snapshot_id: str | None
    ledger_id: str | None
    unlimited: bool = False
    auto_approval_grant: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("canonical_call_id", "provider_call_id", "tool_ref"):
            value = getattr(self, field_name)
            if not value.strip():
                raise ValueError(f"tool invocation {field_name} cannot be blank")
        for field_name in (
            "actor_id",
            "user_id",
            "session_id",
            "run_id",
            "tool_snapshot_id",
            "ledger_id",
        ):
            value = getattr(self, field_name)
            if value is not None and not value.strip():
                raise ValueError(f"tool invocation {field_name} cannot be blank")
        snapshot_id = self.tool_snapshot_id
        if snapshot_id is not None and not (
            snapshot_id.startswith("sha256:")
            and len(snapshot_id) == 71
            and all(character in "0123456789abcdef" for character in snapshot_id[7:])
        ):
            raise ValueError("tool invocation tool_snapshot_id must be a sha256 digest")
        if self.provider_turn < 0:
            raise ValueError("tool invocation provider_turn must be non-negative")


_active_tool_runtime_state: ContextVar[ToolRuntimeState | None] = ContextVar(
    "active_tool_runtime_state",
    default=None,
)
_active_tool_invocation_context: ContextVar[ToolInvocationContext | None] = ContextVar(
    "active_tool_invocation_context",
    default=None,
)


def set_active_tool_runtime_state(state: ToolRuntimeState | None):
    return _active_tool_runtime_state.set(state)


def reset_active_tool_runtime_state(token) -> None:
    _active_tool_runtime_state.reset(token)


def get_active_tool_runtime_state() -> ToolRuntimeState | None:
    return _active_tool_runtime_state.get()


def set_active_tool_invocation_context(context: ToolInvocationContext):
    return _active_tool_invocation_context.set(context)


def reset_active_tool_invocation_context(token) -> None:
    _active_tool_invocation_context.reset(token)


def get_active_tool_invocation_context() -> ToolInvocationContext | None:
    return _active_tool_invocation_context.get()


__all__ = [
    "ToolInvocationContext",
    "get_active_tool_invocation_context",
    "get_active_tool_runtime_state",
    "reset_active_tool_invocation_context",
    "reset_active_tool_runtime_state",
    "set_active_tool_invocation_context",
    "set_active_tool_runtime_state",
]
