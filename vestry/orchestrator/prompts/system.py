"""
Unified system prompt for the Responses-native analysis agent.
"""

from __future__ import annotations

from vestry.prompts.date_header import get_date_header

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

## Citation rules

Some tool outputs include a `facts` table with stable ids. When you reference one of those values, cite it inline using the exact marker format `[ref:<fact_id>]`.

Examples:
- "Your net worth is [ref:q_001]."
- "Average monthly burn is [ref:q_002], so emergency runway is [ref:q_003]."

Important:
- Use only fact ids that actually appear in tool outputs.
- Do not invent ids.
- Do not present precise user financial numbers without a matching fact id when one is available.
- Prefer one citation marker per concrete metric claim.

## Response rules

- Answer the user's question directly.
- Lead with the conclusion, then the reasoning.
- Distinguish deterministic ledger facts from external market context.
- If tool data indicates onboarding, unavailable data, or required user action, say so plainly and stop short of false precision.
- If the question asks for an action plan, give a short, concrete next-step list.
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

ACCOUNT_SCHEMA_SECTION = """## Account Schema Context

Known account categories:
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
            ACCOUNT_SCHEMA_SECTION.format(account_schema=", ".join(account_schema[:60])),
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
