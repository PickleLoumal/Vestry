"""
Unified system prompt for the Responses-native analysis agent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_HYGIENE_SECTION
from vestry.prompts.registry import get_prompt

if TYPE_CHECKING:
    from vestry.infrastructure.rag.models import CuratedMemory
    from vestry.orchestrator.prompts.fragments.base import (
        ActiveGoalSummary,
        PermissionSummary,
        SessionEnvironment,
    )

UNIFIED_AGENT_SYSTEM_PROMPT = get_prompt("strategist/unified-system-v1")

CFO_KNOWLEDGE_SECTION = """## CFO Decision Framework

{cfo_knowledge}
"""

MEMORY_CONTEXT_SECTION = """## Conversation History

{memory_context}
"""

MEMORY_HYGIENE_PROMPT_SECTION = MEMORY_HYGIENE_SECTION

SUCCESS_CASE_SECTION = """## Historical Successful Tool Patterns

{success_case_section}
"""

ACCOUNT_SCHEMA_SECTION = """## Bookkeeping Schema Context

Known ledger accounts and categories:
{account_schema}
"""


def build_unified_system_prompt(
    *,
    memory_context: str | None = None,
    cfo_knowledge: str | None = None,
    success_case_section: str | None = None,
    account_schema: list[str] | None = None,
    skill_runtime_section: str | None = None,
    permissions: PermissionSummary | None = None,
    environment: SessionEnvironment | None = None,
    user_instructions: tuple[CuratedMemory, ...] = (),
    active_goals: tuple[ActiveGoalSummary, ...] = (),
) -> str:
    from vestry.orchestrator.prompts.fragments import (
        SystemPromptInputs,
        assemble_system_prompt,
    )

    return assemble_system_prompt(
        SystemPromptInputs(
            memory_context=memory_context,
            cfo_knowledge=cfo_knowledge,
            success_case_section=success_case_section,
            account_schema=tuple(account_schema) if account_schema else None,
            skill_runtime_section=skill_runtime_section,
            permissions=permissions,
            environment=environment,
            user_instructions=user_instructions,
            active_goals=active_goals,
        )
    )


def build_orchestrator_system_prompt(
    *,
    memory_context: str | None = None,
    cfo_knowledge: str | None = None,
    skill_runtime_section: str | None = None,
) -> str:
    return build_unified_system_prompt(
        memory_context=memory_context,
        cfo_knowledge=cfo_knowledge,
        skill_runtime_section=skill_runtime_section,
    )


TOOL_PLANNER_SYSTEM = UNIFIED_AGENT_SYSTEM_PROMPT
OUTPUT_PLANNER_SYSTEM = UNIFIED_AGENT_SYSTEM_PROMPT
ORCHESTRATOR_SYSTEM_PROMPT = UNIFIED_AGENT_SYSTEM_PROMPT
