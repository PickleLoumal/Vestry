"""
SDUI Presenters - Deterministic UI Generation Layer.

Presenters are the bridge between Strategist semantic intent and concrete Widget JSON.
They implement the "LLM is brain, not paintbrush" principle.

Key Components:
- BasePresenter: Abstract base with common helpers
- PresenterRouter: Routes display_intent to correct Presenter
- Concrete Presenters: One per display intent type

Usage:
    router = PresenterRouter()
    response = router.route(strategist_output, quant_data)
"""

from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.presenters.router import PresenterRouter

__all__ = [
    "BasePresenter",
    "PresenterRouter",
]

