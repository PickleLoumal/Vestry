"""
Unified system prompt for the Responses-native analysis agent.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from vestry.prompts.registry import get_prompt

if TYPE_CHECKING:
    from vestry.orchestrator.prompts.fragments.base import (
        PermissionSummary,
        SessionEnvironment,
    )

UNIFIED_AGENT_SYSTEM_PROMPT = get_prompt("strategist/unified-system-v1")





ACCOUNT_SCHEMA_SECTION = """## Bookkeeping Schema Context

Known ledger accounts and categories:
{account_schema}
"""


def build_unified_system_prompt(
    *,
    account_schema: list[str] | None = None,
    skill_runtime_section: str | None = None,
    permissions: PermissionSummary | None = None,
    environment: SessionEnvironment | None = None,
    goal_portfolio: Mapping[str, Any] | None = None,
) -> str:
    from vestry.orchestrator.prompts.fragments import (
        SystemPromptInputs,
        assemble_system_prompt,
    )

    return assemble_system_prompt(
        SystemPromptInputs(
            account_schema=tuple(account_schema) if account_schema else None,
            skill_runtime_section=skill_runtime_section,
            permissions=permissions,
            environment=environment,
            goal_portfolio=goal_portfolio,
        )
    )


def build_orchestrator_system_prompt(
    *,
    skill_runtime_section: str | None = None,
) -> str:
    return build_unified_system_prompt(
        skill_runtime_section=skill_runtime_section,
    )


TOOL_PLANNER_SYSTEM = UNIFIED_AGENT_SYSTEM_PROMPT
OUTPUT_PLANNER_SYSTEM = UNIFIED_AGENT_SYSTEM_PROMPT
ORCHESTRATOR_SYSTEM_PROMPT = UNIFIED_AGENT_SYSTEM_PROMPT
