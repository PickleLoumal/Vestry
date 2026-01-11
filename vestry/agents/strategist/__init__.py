"""
Strategist Agent - The CFO Orchestrator.

Synthesis agent that combines all agent outputs into actionable financial advice.

Architecture (v4.0 - Intent-Driven):
    - **Content Only**: Generates analysis content, NOT UI decisions
    - **Taxonomy-Driven**: output_schema determines content structure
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
    v4.0 synthesis::

        from vestry.agents.strategist import StrategistAgent
        from vestry.presentation.schemas.contracts import ResponseType

        agent = StrategistAgent()
        result = await agent.synthesize(
            scout=scout_output,
            quant=quant_data,
            output_schema=ResponseType.TACTICAL_ACTION,
            issues=guardian_issues,
            user_query="Should I buy a house?"
        )
        # result.analysis_summary = "..."
        # result.tactical_options = [...]
"""

from .agent import StrategistAgent
from .models import Citation, StrategistOutput

__all__ = ["Citation", "StrategistAgent", "StrategistOutput"]
