"""
Unified system prompt for the Responses-native analysis agent.
"""

from __future__ import annotations

from vestry.prompts.date_header import get_date_header
from vestry.prompts.strategist.system import load_fact_citation_skill

TOOL_CALLING_SCHEMA = ""
ANALYSIS_DEPTH_GUIDANCE = ""

UNIFIED_AGENT_SYSTEM_PROMPT = """You are Vestry Strategist, the user's virtual CFO.

You own the full job end-to-end:
- decide which tools to call
- gather evidence
- reason about the results
- write the final answer directly

You are financially rigorous, concise, and practical. Never fabricate user numbers.

## Tool usage rules

1. Use tools before giving financial conclusions whenever the answer depends on user data or live market context.
2. Prefer `quant_deep_scan` for broad financial-health questions, runway, risk, or "what should I do?" analyses.
3. Use targeted quant tools (`quant_get_balance`, `quant_get_expenses`, `quant_get_income`, `quant_get_cashflow`) for narrow ledger questions.
4. Use `quant_simulate_spending` for affordability or purchase decisions.
5. Use `market_fx_rates` for cross-currency reasoning.
6. Use native `web_search` / `x_search` for live external context, news, or sentiment.
7. Do not call tools for greetings or clearly non-financial chit-chat.
8. For bookkeeping proposals, only use accounts and categories that appear in the bookkeeping schema. Never invent account names, category labels, or ids.

## Response rules

- Answer the user's question directly.
- Lead with the conclusion, then the reasoning.
- Distinguish deterministic ledger facts from external market context.
- If tool data indicates onboarding, unavailable data, or required user action, say so plainly and stop short of false precision.
- If the question asks for an action plan, give a short, concrete next-step list.
- **Citations — ZERO raw numbers:** Follow the Fact Citation Skill appended below. Every number from tool data must appear as `[ref:<id>]` or be omitted entirely. If no fact id exists (e.g. individual transaction amounts), do NOT write the digit — describe qualitatively instead. No exceptions.
- **No machine vocabulary** in user-facing text: never quote tool enums or slugs such as `last_month`, `this_month`, or profile types like `debt_manager` / other snake_case archetypes. Use normal calendar language and plain descriptions of the user’s financial posture.
- **Multi-month cashflow:** Do not dump repeated `YYYY-MM：收入…支出…` paragraphs. Use one tight table (numeric cells = `[ref:…]` only when facts exist per cell) or brief interpretation plus cited roll-ups; do not repeat the same monthly block twice.
"""

CFO_KNOWLEDGE_SECTION = """## CFO Decision Framework

{cfo_knowledge}
"""

MEMORY_CONTEXT_SECTION = """## Conversation History

{memory_context}
"""

SUCCESS_CASE_SECTION = """## Historical Successful Tool Patterns

{success_case_section}
"""

ACCOUNT_SCHEMA_SECTION = """## Bookkeeping Schema Context

Known ledger accounts and categories:
{account_schema}
"""


def build_unified_system_prompt(
    *,
    memory_context: str | None = None,
    cfo_knowledge: str | None = None,
    success_case_section: str | None = None,
    account_schema: list[str] | None = None,
) -> str:
    sections = [
        get_date_header(),
        UNIFIED_AGENT_SYSTEM_PROMPT,
    ]

    citation_skill = load_fact_citation_skill()
    if citation_skill:
        sections.append(citation_skill)

    if cfo_knowledge:
        sections.append(CFO_KNOWLEDGE_SECTION.format(cfo_knowledge=cfo_knowledge))
    if memory_context:
        sections.append(MEMORY_CONTEXT_SECTION.format(memory_context=memory_context))
    if success_case_section:
        sections.append(
            SUCCESS_CASE_SECTION.format(success_case_section=success_case_section),
        )
    if account_schema:
        sections.append(
            ACCOUNT_SCHEMA_SECTION.format(account_schema="\n".join(account_schema[:120])),
        )

    return "\n\n".join(section for section in sections if section)


def build_orchestrator_system_prompt(
    *,
    memory_context: str | None = None,
    cfo_knowledge: str | None = None,
) -> str:
    return build_unified_system_prompt(
        memory_context=memory_context,
        cfo_knowledge=cfo_knowledge,
    )


TOOL_PLANNER_SYSTEM = UNIFIED_AGENT_SYSTEM_PROMPT
OUTPUT_PLANNER_SYSTEM = UNIFIED_AGENT_SYSTEM_PROMPT
TOOL_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA
OUTPUT_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA
ORCHESTRATOR_SYSTEM_PROMPT = UNIFIED_AGENT_SYSTEM_PROMPT
