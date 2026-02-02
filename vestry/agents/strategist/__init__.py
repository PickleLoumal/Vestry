"""
Strategist Agent - The CFO Orchestrator.

Synthesis agent that combines all agent outputs into actionable financial advice.

Architecture (v5.0 - Markdown-First):
    - **Content Only**: Generates markdown content, NOT UI decisions
    - **RAG-Aware**: Optional CFO knowledge injection
    - **Pydantic Validation**: Structured output with `StrategistOutput`
    - **LLM Temperature 0.1**: Near-deterministic advice generation

Components:
    StrategistAgent:
        Main agent class. Synthesizes Scout intelligence, Quant metrics,
        and Guardian issues into coherent advice.

    models:
        - `Citation`: Source citation for advice
        - `StrategistOutput`: Content-focused output format

Example:
    v5.0 synthesis::

        from vestry.agents.strategist import StrategistAgent
        agent = StrategistAgent()
        result = await agent.synthesize(
            scout=scout_output,
            quant=quant_data,
            issues=guardian_issues,
            user_query="Should I buy a house?"
        )
        # result.markdown = "..."
"""

from .agent import StrategistAgent
from .models import Citation, StrategistOutput

__all__ = ["Citation", "StrategistAgent", "StrategistOutput"]
