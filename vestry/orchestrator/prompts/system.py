"""
System prompt templates for orchestrator tool calling.

Prompt constants are defined in vestry.prompts.orchestrator.system (centralized).
This module re-exports them and provides the build function.
"""

from __future__ import annotations

from vestry.prompts.date_header import get_date_header
from vestry.prompts.orchestrator.system import (
    ANALYSIS_DEPTH_GUIDANCE,
    CFO_KNOWLEDGE_SECTION,
    MEMORY_CONTEXT_SECTION,
    ORCHESTRATOR_SYSTEM_PROMPT,
)

# Legacy alias kept for backward compat; no longer appended to prompt.
TOOL_CALLING_SCHEMA = ""


def build_orchestrator_system_prompt(
    *,
    memory_context: str | None = None,
    cfo_knowledge: str | None = None,
) -> str:
    """Build orchestrator system prompt with optional dynamic context sections.

    Uses PromptAssembler for LangFuse integration with local fallback.
    """
    from vestry.prompts.assembler import get_prompt_assembler

    assembler = get_prompt_assembler()
    base = assembler.get_prompt("orchestrator/system-v1", fallback=ORCHESTRATOR_SYSTEM_PROMPT)

    sections = [get_date_header(), base, ANALYSIS_DEPTH_GUIDANCE]

    if cfo_knowledge:
        sections.append(CFO_KNOWLEDGE_SECTION.format(cfo_knowledge=cfo_knowledge))
    if memory_context:
        sections.append(MEMORY_CONTEXT_SECTION.format(memory_context=memory_context))

    return "\n\n".join(sections)


# Compatibility aliases for remaining legacy orchestrator paths.
TOOL_PLANNER_SYSTEM = ORCHESTRATOR_SYSTEM_PROMPT
OUTPUT_PLANNER_SYSTEM = ORCHESTRATOR_SYSTEM_PROMPT
TOOL_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA
OUTPUT_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA
