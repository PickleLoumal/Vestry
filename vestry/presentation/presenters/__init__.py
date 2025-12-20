"""
SDUI Presenters - Deterministic UI Generation.

The bridge between LLM semantic intent and concrete widget JSON.
Implements the "LLM is brain, not paintbrush" principle - the LLM decides
WHAT to show, Presenters decide HOW to render it.

Architecture:
    1. Strategist outputs a `display_intent` (e.g., "show_expense_breakdown")
    2. PresenterRouter maps intent to the correct Presenter class
    3. Presenter generates deterministic Widget JSON from Quant data
    4. Frontend renders widgets without any parsing/decision logic

Components:
    BasePresenter:
        Abstract base class with common formatting helpers.
        All concrete presenters inherit from this.

    PresenterRouter:
        Maps `display_intent` strings to Presenter instances.
        Handles fallback when intent is unknown.

    Concrete Presenters:
        - `MetricPresenter`: Net worth, burn rate cards
        - `ExpensePresenter`: Category breakdowns, pie charts
        - `CashflowPresenter`: Income vs expense timelines
        - `TacticalPresenter`: Actionable advice with steps
        - `SimulationPresenter`: Monte Carlo, shock scenarios
        - `OnboardingPresenter`: Empty data state guidance
        - `FallbackPresenter`: Generic markdown fallback
        - `ErrorPresenter`: Error state with recovery hints

Example:
    Routing a Strategist output::

        from vestry.presentation.presenters import PresenterRouter

        router = PresenterRouter()
        response = router.route(
            display_intent="show_expense_breakdown",
            strategist_output=strategist_result,
            quant_data=quant_report,
        )
        # Returns ChatContractResponse with widgets list
"""

from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.presenters.router import PresenterRouter

__all__ = [
    "BasePresenter",
    "PresenterRouter",
]

