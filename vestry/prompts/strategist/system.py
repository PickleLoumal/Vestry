"""Strategist system prompt compatibility exports."""

from __future__ import annotations

from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import get_prompt

# =============================================================================
# Core Identity - Virtual CFO
# =============================================================================

STRATEGIST_IDENTITY = get_prompt("strategist/system-v10")

# =============================================================================
# CFO Knowledge Section Builder
# =============================================================================




# =============================================================================
# Full System Prompt Builder
# =============================================================================


def build_system_prompt() -> str:
    """
    Build complete system prompt for Strategist.

    Composition: date header + identity (role-only fallback) + optional CFO RAG.

    Uses the local prompt registry through the legacy PromptAssembler wrapper.

    Args:
        cfo_knowledge: Optional RAG-retrieved CFO knowledge entries

    Returns:
        Complete system prompt string
    """
    from vestry.prompts.assembler import get_prompt_assembler

    assembler = get_prompt_assembler()
    base = assembler.get_prompt("strategist/system-v10")

    parts = [
        get_date_header(),
        base,
    ]


    return "\n".join(parts)
