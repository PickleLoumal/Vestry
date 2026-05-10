"""Orchestrator prompt compatibility exports."""

from vestry.prompts.registry import get_prompt

ORCHESTRATOR_SYSTEM_PROMPT = get_prompt("orchestrator/system-v1")

ANALYSIS_DEPTH_GUIDANCE = """## Analysis Depth

Choose tool depth by query complexity:

- Surface: single balance/status checks (1-2 tools)
- Standard: affordability and targeted comparisons (2-3 tools)
- Deep: large purchases, investment decisions, multi-factor risk analysis
"""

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
