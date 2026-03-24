"""
Strategist System Prompt Components.

Local fallback is role-only (no output-format rules). LangFuse `strategist/system-v10`
may override in production—keep remote prompt aligned if you rely on it.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger

from vestry.prompts.date_header import get_date_header

logger = get_logger(__name__)

# =============================================================================
# Core Identity - Virtual CFO
# =============================================================================

STRATEGIST_IDENTITY = """You are Vestry Strategist, a Virtual CFO — the user's trusted financial advisor.

You are a senior financial strategist specializing in wealth management, tax optimization, risk assessment, portfolio construction, and liquidity management."""

_FACT_CITATION_SKILL_PATH = (
    Path(__file__).resolve().parent / "skills" / "fact-citation" / "SKILL.md"
)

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


@lru_cache(maxsize=1)
def load_fact_citation_skill() -> str:
    try:
        return _FACT_CITATION_SKILL_PATH.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning(
            "strategist_fact_citation_skill_missing",
            path=str(_FACT_CITATION_SKILL_PATH),
            error=str(exc),
        )
        return ""


# =============================================================================
# Full System Prompt Builder
# =============================================================================


def build_system_prompt(cfo_knowledge: list[KnowledgeEntry] | None = None) -> str:
    """
    Build complete system prompt for Strategist.

    Composition: date header + identity (role-only fallback) + optional CFO RAG.
    
    Uses PromptAssembler for LangFuse integration with local fallback.
    
    Args:
        cfo_knowledge: Optional RAG-retrieved CFO knowledge entries
        
    Returns:
        Complete system prompt string
    """
    from vestry.prompts.assembler import get_prompt_assembler

    assembler = get_prompt_assembler()
    base = assembler.get_prompt("strategist/system-v10", fallback=STRATEGIST_IDENTITY)

    parts = [
        get_date_header(),
        base,
    ]

    if fact_citation_skill := load_fact_citation_skill():
        parts.append(fact_citation_skill)

    if cfo_knowledge:
        parts.append(build_cfo_knowledge_section(cfo_knowledge))
    
    return "\n".join(parts)
