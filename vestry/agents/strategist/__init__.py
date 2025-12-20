"""
Strategist Agent - The CFO Orchestrator.

Synthesis agent that combines all agent outputs into actionable financial advice.
The "brain" of SDUI - decides WHAT to show, not HOW to render it.

Architecture (v3.0 - SDUI):
    - **Semantic Intent Output**: Returns `display_intent` for Presenter routing
    - **Atomic Prompts**: Uses PromptAssembler for composable prompt building
    - **Pydantic Validation**: Structured output with `StrategistOutputV2`
    - **LLM Temperature 0**: Deterministic advice generation

Components:
    StrategistAgent:
        Main agent class. Synthesizes Scout intelligence, Quant metrics,
        and Guardian issues into coherent advice.

    models:
        - `Assessment`: Individual recommendation with rationale
        - `StrategistOutput`: Legacy output format
        - `StrategistOutputV2`: SDUI format with display_intent

    prompts:
        Prompt building helpers specific to Strategist.

SDUI Display Intents:
    The Strategist outputs one of these intents, which the PresenterRouter
    maps to a concrete Presenter:

    - `show_net_worth_summary`: Net worth cards with breakdown
    - `show_expense_breakdown`: Category pie chart + table
    - `show_burn_rate_analysis`: Burn rate with runway projection
    - `show_simulation_results`: Monte Carlo / shock scenarios
    - `show_tactical_advice`: Actionable steps with timelines
    - `show_error`: Error state with recovery guidance
    - `show_onboarding`: Empty data state guidance

Example:
    SDUI synthesis::

        from vestry.agents.strategist import StrategistAgent

        agent = StrategistAgent()
        result = await agent.synthesize_sdui(
            scout_data=scout_output,
            quant_data=quant_report,
            guardian_issues=issues,
            user_query="Should I buy a house?"
        )
        # result.display_intent = "show_tactical_advice"
        # result.assessments = [Assessment(...), ...]
"""

from .agent import StrategistAgent
from .models import Assessment, StrategistOutput

__all__ = ["Assessment", "StrategistAgent", "StrategistOutput"]
