"""
Strategist Agent Prompts.

LangFuse Names:
- strategist/synthesis-v1

Components:
- STRATEGIST_SYNTHESIS_V1: Base synthesis prompt template
- CITATION_SYSTEM: Citation format rules (3-part: [[label:value:source]])
- CFO_MEMO_FORMAT: CFO Decision Memo structure (I-IV sections)
- STRATEGIST_OUTPUT_SCHEMA: JSON output schema
- TACTICAL_OPTIONS_REQUIREMENTS: Tactical options guidelines
"""

from vestry.prompts.strategist.synthesis import (
    CFO_MEMO_FORMAT,
    CITATION_SYSTEM,
    STRATEGIST_OUTPUT_SCHEMA,
    STRATEGIST_SYNTHESIS_V1,
    TACTICAL_OPTIONS_REQUIREMENTS,
)

__all__ = [
    "CFO_MEMO_FORMAT",
    "CITATION_SYSTEM",
    "STRATEGIST_OUTPUT_SCHEMA",
    "STRATEGIST_SYNTHESIS_V1",
    "TACTICAL_OPTIONS_REQUIREMENTS",
]
