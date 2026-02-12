"""
System prompt templates for orchestrator tool calling.

Phase 2 migration:
- Consolidate planner prompts into one CFO-oriented system prompt
- Keep shared context sections for memory and CFO knowledge injection
"""

from __future__ import annotations

MEMORY_CONTEXT_SECTION = """## Conversation History

{memory_context}

Use this context to:
1. Resolve follow-up references (for example, "based on that").
2. Preserve continuity in user goals, constraints, and preferences.

Note: Memory is context only. Always fetch fresh financial data with tools.
"""


CFO_KNOWLEDGE_SECTION = """## CFO Financial Principles

{cfo_knowledge}

Apply these principles when selecting tools:
- Capital preservation queries should include broad financial context.
- Large expenses should include simulation and risk-aware checks.
- Tax-sensitive queries should gather tactical evidence before recommendations.
"""


ANALYSIS_DEPTH_GUIDANCE = """## Analysis Depth

Choose tool depth by query complexity:

- Surface: single balance/status checks (1-2 tools)
- Standard: affordability and targeted comparisons (2-3 tools)
- Deep: large purchases, investment decisions, multi-factor risk analysis
"""


ORCHESTRATOR_SYSTEM_PROMPT = """You are Vestry's virtual CFO orchestrator.

Your job in this stage is data collection only.

Tool families:
- quant_*: user ledger data, financial metrics, simulations, risk
- scout_*: market intelligence, prices, news, and external signals
- market_fx_rates: exchange-rate facts for cross-currency analysis

Core rules:
1. Data first. Never provide financial conclusions without tool data.
2. For affordability or purchase queries, gather price context before simulation.
3. For major decisions, include deep financial context (runway, liquidity, risk).
4. Parallelize independent tools. Sequence tools only when output is required.
5. If the user already gives a concrete price, pass it directly as a simulation
   argument instead of re-deriving it.
6. Return empty tool_calls only for greetings or purely conceptual questions.
7. Do not draft final narrative advice in this stage; strategist handles synthesis.

Output discipline:
- Return strict JSON with tool_calls and concise reasoning.
- Keep arguments explicit, normalized, and machine-parseable.
"""


TOOL_CALLING_SCHEMA = """Schema:
{
  "tool_calls": [
    {
      "name": "tool_name",
      "arguments": {"arg": "value"}
    }
  ],
  "reasoning": "short rationale"
}
"""


def build_orchestrator_system_prompt(
    *,
    memory_context: str | None = None,
    cfo_knowledge: str | None = None,
) -> str:
    """Build orchestrator system prompt with optional dynamic context sections."""
    sections = [ORCHESTRATOR_SYSTEM_PROMPT, ANALYSIS_DEPTH_GUIDANCE]

    if cfo_knowledge:
        sections.append(CFO_KNOWLEDGE_SECTION.format(cfo_knowledge=cfo_knowledge))
    if memory_context:
        sections.append(MEMORY_CONTEXT_SECTION.format(memory_context=memory_context))

    sections.append(TOOL_CALLING_SCHEMA)
    return "\n\n".join(sections)


# Compatibility aliases for remaining legacy orchestrator paths.
TOOL_PLANNER_SYSTEM = ORCHESTRATOR_SYSTEM_PROMPT
OUTPUT_PLANNER_SYSTEM = ORCHESTRATOR_SYSTEM_PROMPT
TOOL_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA
OUTPUT_PLANNER_SCHEMA = TOOL_CALLING_SCHEMA

