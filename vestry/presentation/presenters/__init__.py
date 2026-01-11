"""
Presenters - Deterministic UI Generation.

v4.0 Architecture:
- Routes based on ResponseType from taxonomy (not display_intent)
- Consolidated presenters: GeneralPresenter handles most cases
- Strategist generates content only, Presenters handle UI rendering

The bridge between LLM content and concrete widget JSON.
Implements the "LLM is brain, not paintbrush" principle - taxonomy decides
WHAT to show, Presenters decide HOW to render it.

Architecture:
    1. Taxonomy defines `output_schema` (ResponseType) for each intent
    2. PresenterRouter maps ResponseType to the correct Presenter class
    3. Presenter generates deterministic Widget JSON from Quant data
    4. Frontend renders widgets without any parsing/decision logic

Components:
    BasePresenter:
        Abstract base class with common formatting helpers.
        All concrete presenters inherit from this.

    PresenterRouter:
        Maps `ResponseType` to Presenter instances.
        Uses route_by_schema() for taxonomy-driven routing.

    Concrete Presenters:
        - `GeneralPresenter`: GENERAL_ADVICE, DEEP_CONTEXT (consolidated)
        - `TacticalPresenter`: TACTICAL_ACTION - actionable advice with steps
        - `SimulationPresenter`: SIMULATION_MATRIX - comparisons, trade-offs
        - `OnboardingPresenter`: Empty data state guidance
        - `ErrorPresenter`: Error state with recovery hints

Example:
    Routing based on output_schema::

        from vestry.presentation.presenters import PresenterRouter
        from vestry.presentation.schemas.contracts import ResponseType

        router = PresenterRouter()
        response = router.route_by_schema(
            output_schema=ResponseType.TACTICAL_ACTION,
            strategist_output=strategist_result,
            quant_data=quant_report,
        )
        # Returns WidgetResponse with layout and widgets
"""

from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.presenters.router import PresenterRouter

__all__ = [
    "BasePresenter",
    "PresenterRouter",
]
