"""Misc runtime tool handlers.

The ``skill`` tool closure (the only handler defined inline in the former
``create_tool_registry`` that is not a domain calculator). ``ask_user_question``,
``remember`` and ``tool_search`` handlers come from their own modules and are
wired directly in ``registry.create_tool_registry``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from vestry.orchestrator.tool_outcome import ToolOutcome, ToolResponseAction
from vestry.runtime.skills.constants import SKILL_TOOL_NAME
from vestry.runtime.skills.skill_tool import skill_tool_handler


def build_skill_handler():
    async def skill_tool(arguments: dict[str, Any]) -> dict[str, Any] | ToolOutcome:
        result = await skill_tool_handler(arguments)
        if result.get("error_code") == "unknown_skill":
            return replace(
                ToolOutcome.from_handler_output(
                    tool_name=SKILL_TOOL_NAME, output=result
                ),
                response_action=ToolResponseAction.REPAIR_CALL,
            )
        return result

    return skill_tool
