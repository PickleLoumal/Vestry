"""
Prompt templates for the tool-driven orchestrator.
"""

from vestry.orchestrator.prompts.memory_dream import (
    DREAM_GUARDRAILS_SECTION,
    DREAM_OP_SCHEMA,
    DREAM_SYSTEM_PROMPT,
    build_dream_user_prompt,
)
from vestry.orchestrator.prompts.memory_profile_dream import (
    PROFILE_DREAM_SCHEMA,
    PROFILE_DREAM_SYSTEM_PROMPT,
    build_profile_dream_user_prompt,
)
from vestry.orchestrator.prompts.memory_taxonomy import (
    MEMORY_FRESHNESS_TEMPLATE,
    MEMORY_HYGIENE_SECTION,
    MEMORY_TAXONOMY_SECTION,
    MEMORY_TYPES,
    REMEMBER_TOOL_USAGE_NUDGE,
    TRUSTING_RECALL_SECTION,
    WHAT_NOT_TO_SAVE_SECTION,
)
from vestry.orchestrator.prompts.system import (
    ANALYSIS_DEPTH_GUIDANCE,
    CFO_KNOWLEDGE_SECTION,
    MEMORY_CONTEXT_SECTION,
    MEMORY_HYGIENE_PROMPT_SECTION,
    ORCHESTRATOR_SYSTEM_PROMPT,
    TOOL_CALLING_SCHEMA,
    build_orchestrator_system_prompt,
)

__all__ = [
    "ORCHESTRATOR_SYSTEM_PROMPT",
    "TOOL_CALLING_SCHEMA",
    "MEMORY_CONTEXT_SECTION",
    "MEMORY_HYGIENE_PROMPT_SECTION",
    "CFO_KNOWLEDGE_SECTION",
    "ANALYSIS_DEPTH_GUIDANCE",
    "build_orchestrator_system_prompt",
    "MEMORY_TYPES",
    "MEMORY_TAXONOMY_SECTION",
    "WHAT_NOT_TO_SAVE_SECTION",
    "TRUSTING_RECALL_SECTION",
    "REMEMBER_TOOL_USAGE_NUDGE",
    "MEMORY_FRESHNESS_TEMPLATE",
    "MEMORY_HYGIENE_SECTION",
    "DREAM_OP_SCHEMA",
    "DREAM_GUARDRAILS_SECTION",
    "DREAM_SYSTEM_PROMPT",
    "build_dream_user_prompt",
    "PROFILE_DREAM_SCHEMA",
    "PROFILE_DREAM_SYSTEM_PROMPT",
    "build_profile_dream_user_prompt",
]
