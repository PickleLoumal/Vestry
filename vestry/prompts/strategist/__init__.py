"""
Strategist Agent Prompts.

Modules:
- system.py: Runtime prompt building for StrategistAgent

Key Exports:
- build_system_prompt: Main function for agent system prompt

Note: Fact-citation protocol is a runtime Skill
(``vestry/runtime/skills/library/fact-citation/``), injected via LangGraph
synthesis, not this module.
Note: legacy synthesis templates were removed in v9.0. Local registry files are
the prompt source of truth.
"""

from vestry.prompts.strategist.system import (
    STRATEGIST_IDENTITY,
    build_cfo_knowledge_section,
    build_system_prompt,
)

__all__ = [
    "STRATEGIST_IDENTITY",
    "build_cfo_knowledge_section",
    "build_system_prompt",
]
