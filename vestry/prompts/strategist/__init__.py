"""
Strategist Agent Prompts.

Modules:
- system.py: Runtime prompt building for StrategistAgent

Key Exports:
- build_system_prompt: Main function for agent system prompt

Note: Citation system removed in v8.0. Guardian handles post-hoc verification.
Note: synthesis.py (LangFuse templates) removed in v9.0. Single source of truth.
"""

from vestry.prompts.strategist.system import (
    STRATEGIST_IDENTITY,
    build_cfo_knowledge_section,
    build_system_prompt,
)

__all__ = [
    "build_system_prompt",
    "build_cfo_knowledge_section",
    "STRATEGIST_IDENTITY",
]
