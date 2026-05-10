"""Strategist system prompt compatibility exports."""

from __future__ import annotations

from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import get_prompt

# =============================================================================
# Core Identity - Virtual CFO
# =============================================================================

STRATEGIST_IDENTITY = get_prompt("strategist/system-v10")

# =============================================================================
# CFO Knowledge Section Builder
# =============================================================================


def build_cfo_knowledge_section(cfo_knowledge: list[KnowledgeEntry]) -> str:
    """
    Build CFO knowledge section from RAG-retrieved entries.

    Args:
        cfo_knowledge: List of KnowledgeEntry from RAG retrieval

    Returns:
        Formatted markdown section for prompt injection
    """
    if not cfo_knowledge:
        return ""

    section = "\n## CFO Decision Framework (Retrieved Context)\n\n"
    section += "Use these principles to guide your analysis:\n\n"

    for entry in cfo_knowledge:
        content = entry.content.strip()
        if len(content) > 500:
            content = content[:500].rstrip() + "..."
        section += f"### {entry.title}\n{content}\n\n"

    return section


# =============================================================================
# Full System Prompt Builder
# =============================================================================


def build_system_prompt(cfo_knowledge: list[KnowledgeEntry] | None = None) -> str:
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

    if cfo_knowledge:
        parts.append(build_cfo_knowledge_section(cfo_knowledge))

    return "\n".join(parts)
