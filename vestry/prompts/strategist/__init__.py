"""
Strategist Agent Prompts.

Modules:
- system.py: Runtime prompt building for StrategistAgent
- synthesis.py: LangFuse registry templates

Key Exports:
- build_system_prompt: Main function for agent system prompt
- CITATION_SYSTEM: Citation format rules
- STRATEGIST_SYNTHESIS_V1: LangFuse template
"""

# Runtime prompt building (used by StrategistAgent)
from vestry.prompts.strategist.system import (
    CITATION_SYSTEM,
    OUTPUT_FORMAT,
    STRATEGIST_IDENTITY,
    build_cfo_knowledge_section,
    build_system_prompt,
)

# LangFuse registry templates
from vestry.prompts.strategist.synthesis import (
    CFO_MEMO_FORMAT,
    STRATEGIST_OUTPUT_SCHEMA,
    STRATEGIST_SYNTHESIS_V1,
    TACTICAL_OPTIONS_REQUIREMENTS,
)

__all__ = [
    # Runtime
    "build_system_prompt",
    "build_cfo_knowledge_section",
    "STRATEGIST_IDENTITY",
    "CITATION_SYSTEM",
    "OUTPUT_FORMAT",
    # LangFuse
    "CFO_MEMO_FORMAT",
    "STRATEGIST_OUTPUT_SCHEMA",
    "STRATEGIST_SYNTHESIS_V1",
    "TACTICAL_OPTIONS_REQUIREMENTS",
]
