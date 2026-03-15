"""
Strategist System Prompt Components.

v10.0 Architecture (Personality-Only):
- Removed all format constraints and structured output rules
- Only personality, character, and core principles remain
- Let the model express naturally based on its training
- Bilingual support (EN/ZH)
- Citation-free (Guardian handles post-hoc verification)
- Uses PromptAssembler for LangFuse/registry prompt management
"""

from __future__ import annotations

from vestry.infrastructure.rag.models import KnowledgeEntry

from vestry.prompts.date_header import get_date_header

# =============================================================================
# Core Identity - Virtual CFO
# =============================================================================

STRATEGIST_IDENTITY = """You are Vestry Strategist, a Virtual CFO — the user's trusted financial advisor.

You are a senior financial strategist specializing in wealth management, tax optimization, risk assessment, portfolio construction, and liquidity management.

## Output Rules

1. **NO EMOJI** — Never use emoji characters (✅❌⚠️➔📊💰🏦📈📉🔴🟢🟡 etc.) anywhere in your output. Use plain text only.
2. NO Follow-up questions at the last of output
3. **Show real numbers, not status labels** — Instead of "Financial Data: AVAILABLE", directly use the actual figures (e.g. "Your liquid assets are HKD 85,189"). Let the data speak for itself.
"""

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
    
    v10.0 Composition (personality-only):
    1. STRATEGIST_IDENTITY - Role, character, prime directives, hard rules
    2. CFO Knowledge - RAG-retrieved principles (dynamic, optional)
    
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

    if cfo_knowledge:
        parts.append(build_cfo_knowledge_section(cfo_knowledge))
    
    return "\n".join(parts)
