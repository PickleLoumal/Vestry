"""Misc runtime tool handlers.

The ``skill`` tool closure (the only handler defined inline in the former
``create_tool_registry`` that is not a domain calculator). ``ask_user_question``,
``remember`` and ``tool_search`` handlers come from their own modules and are
wired directly in ``registry.create_tool_registry``.
"""

from __future__ import annotations

from typing import Any

from vestry.runtime.skills.skill_tool import skill_tool_handler


def build_skill_handler():
    async def skill_tool(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await skill_tool_handler(arguments)
        return result

    return skill_tool
