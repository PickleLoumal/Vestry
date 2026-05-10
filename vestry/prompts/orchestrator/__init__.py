"""
Orchestrator Prompt Components.

Centralized prompt constants for the tool-driven orchestrator.
Build functions remain in vestry.orchestrator.prompts.system.
"""

from vestry.prompts.orchestrator.system import (
    ANALYSIS_DEPTH_GUIDANCE,
    CFO_KNOWLEDGE_SECTION,
    MEMORY_CONTEXT_SECTION,
    ORCHESTRATOR_SYSTEM_PROMPT,
)

__all__ = [
    "ANALYSIS_DEPTH_GUIDANCE",
    "CFO_KNOWLEDGE_SECTION",
    "MEMORY_CONTEXT_SECTION",
    "ORCHESTRATOR_SYSTEM_PROMPT",
]
