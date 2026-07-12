"""User-facing Automation prompt contract."""

from __future__ import annotations

import re
from collections.abc import Iterable

_FUNCTION_CALL_RE = re.compile(r"\b[a-z][a-z0-9_]{2,}\s*\([^\n)]*\)", re.IGNORECASE)
_API_PARAMETER_RE = re.compile(
    r"\b[a-z][a-z0-9_]*\s*=\s*(?:['\"][^'\"]*['\"]|true|false|null|-?\d)",
    re.IGNORECASE,
)
_TOOL_CALL_RE = re.compile(
    r"\b(?:call|invoke|execute)\s+(?:the\s+)?(?:tool|function|capability)\b|"
    r"(?:调用|执行)\s*(?:工具|函数|能力)",
    re.IGNORECASE,
)


def validate_automation_instruction(
    instruction: str,
    *,
    capability_names: Iterable[str] = (),
) -> str:
    """Return a normalized prompt or reject leaked execution mechanics."""
    if not instruction.strip():
        raise ValueError("instruction is required")
    lowered = instruction.casefold()
    leaked = sorted(
        {
            name.strip()
            for name in capability_names
            if name.strip() and name.strip().casefold() in lowered
        }
    )
    if (
        leaked
        or _FUNCTION_CALL_RE.search(instruction)
        or _API_PARAMETER_RE.search(instruction)
        or _TOOL_CALL_RE.search(instruction)
    ):
        detail = f": {', '.join(leaked)}" if leaked else ""
        raise ValueError(
            "Automation instruction must not contain tool calls, capability names, "
            f"or API-style parameters{detail}"
        )
    return instruction


__all__ = ["validate_automation_instruction"]
