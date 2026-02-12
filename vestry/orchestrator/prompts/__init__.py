"""
Prompt templates for the tool-driven orchestrator.
"""

from vestry.orchestrator.prompts.system import (
    ANALYSIS_DEPTH_GUIDANCE,
    CFO_KNOWLEDGE_SECTION,
    MEMORY_CONTEXT_SECTION,
    ORCHESTRATOR_SYSTEM_PROMPT,
    TOOL_CALLING_SCHEMA,
    build_orchestrator_system_prompt,
)

__all__ = [
    "ORCHESTRATOR_SYSTEM_PROMPT",
    "TOOL_CALLING_SCHEMA",
    "MEMORY_CONTEXT_SECTION",
    "CFO_KNOWLEDGE_SECTION",
    "ANALYSIS_DEPTH_GUIDANCE",
    "build_orchestrator_system_prompt",
]
