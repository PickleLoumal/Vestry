"""
Unified system prompt for the Responses-native analysis agent.
"""

from __future__ import annotations

from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_HYGIENE_SECTION
from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import get_prompt

TOOL_CALLING_SCHEMA = ""

# Sentinel returned by ``MemoryContext.to_prompt_context`` when no curated /
# tiered / session memory is available. We treat it as "empty" so the
# hygiene section is not injected on cold starts (avoids spending tokens on
# rules that can't apply yet).
_EMPTY_MEMORY_SENTINEL = "No conversation history available."
ANALYSIS_DEPTH_GUIDANCE = ""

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
) -> str:
    sections = [
        get_date_header(),
        UNIFIED_AGENT_SYSTEM_PROMPT,
    ]

    if skill_runtime_section:
        sections.append(skill_runtime_section)

    if cfo_knowledge:
        sections.append(CFO_KNOWLEDGE_SECTION.format(cfo_knowledge=cfo_knowledge))
    if memory_context:
        sections.append(MEMORY_CONTEXT_SECTION.format(memory_context=memory_context))
        # Only inject the hygiene block when there is real memory content to
        # discipline — the sentinel string means the retrieval layer found
        # nothing, so the rules have nothing to bind to.
        if memory_context.strip() != _EMPTY_MEMORY_SENTINEL:
            sections.append(MEMORY_HYGIENE_PROMPT_SECTION)
    if success_case_section:
        sections.append(
            SUCCESS_CASE_SECTION.format(success_case_section=success_case_section),
        )
    if account_schema:
        sections.append(
            ACCOUNT_SCHEMA_SECTION.format(account_schema="\n".join(account_schema[:120])),
        )

    return "\n\n".join(section for section in sections if section)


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
TOOL_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA
OUTPUT_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA
ORCHESTRATOR_SYSTEM_PROMPT = UNIFIED_AGENT_SYSTEM_PROMPT
