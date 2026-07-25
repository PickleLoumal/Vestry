"""
Strategist Agent Prompts.

Modules:
- system.py: Runtime prompt building for StrategistAgent

Key Exports:
- build_system_prompt: Main function for agent system prompt

Note: Claim attribution is an inline output contract in the unified Strategist
prompt; deterministic compilation and confidence flags are runtime-owned.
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
