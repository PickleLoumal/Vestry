"""
PresenterRouter - Routes Strategist Intent to Correct Presenter.

This is the central routing mechanism for SDUI v2.
Maps display_intent strings to concrete Presenter classes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.logging import get_logger
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import WidgetResponse

if TYPE_CHECKING:
    from vestry.agents.quant.models import QuantReport, SpendingSimulationReport

logger = get_logger(__name__)


# =============================================================================
# Presenter Imports (lazy to avoid circular imports)
# =============================================================================


def _get_presenter_map() -> dict[str, type[BasePresenter]]:
    """Lazily load presenter map to avoid circular imports."""
    from vestry.presentation.presenters.error_presenter import ErrorPresenter
    from vestry.presentation.presenters.expense_presenter import ExpensePresenter
    from vestry.presentation.presenters.metric_presenter import MetricPresenter
    from vestry.presentation.presenters.cashflow_presenter import CashflowPresenter
    from vestry.presentation.presenters.onboarding_presenter import OnboardingPresenter
    from vestry.presentation.presenters.simulation_presenter import SimulationPresenter
    from vestry.presentation.presenters.tactical_presenter import TacticalPresenter
    from vestry.presentation.presenters.fallback_presenter import FallbackPresenter

    return {
        "show_single_metric": MetricPresenter,
        "show_expense_breakdown": ExpensePresenter,
        "show_income_breakdown": ExpensePresenter,  # Reuse with income focus
        "show_cashflow_trend": CashflowPresenter,
        "show_simulation_result": SimulationPresenter,
        "show_tactical_advice": TacticalPresenter,
        "show_error": ErrorPresenter,
        "show_onboarding": OnboardingPresenter,
        # Fallback for unknown intents
        "_fallback": FallbackPresenter,
    }


class PresenterRouter:
    """
    Routes display_intent to the appropriate Presenter.

    Usage:
        router = PresenterRouter()

        # Route based on Strategist output
        response = router.route(
            display_intent="show_expense_breakdown",
            quant_data=quant_report,
            strategist_output=strategist_result,
            health=health_report,
        )

        # Or handle health-based routing directly
        if health.is_critical():
            response = router.render_system_error(health)
    """

    def __init__(self):
        self._presenter_map: dict[str, type[BasePresenter]] | None = None

    @property
    def presenter_map(self) -> dict[str, type[BasePresenter]]:
        """Lazy-load presenter map."""
        if self._presenter_map is None:
            self._presenter_map = _get_presenter_map()
        return self._presenter_map

    def route(
        self,
        display_intent: str,
        quant_data: QuantReport | SpendingSimulationReport | None = None,
        strategist_output: dict[str, Any] | None = None,
        health: DataHealthReport | None = None,
    ) -> WidgetResponse:
        """
        Route to the correct presenter based on display_intent.

        Args:
            display_intent: Semantic intent from Strategist (e.g., "show_expense_breakdown")
            quant_data: QuantReport or SpendingSimulationReport
            strategist_output: Full strategist output dict
            health: Optional DataHealthReport for warnings

        Returns:
            WidgetResponse from the selected presenter
        """
        presenter_class = self.presenter_map.get(
            display_intent,
            self.presenter_map["_fallback"],
        )

        logger.info(
            "presenter_router_route",
            display_intent=display_intent,
            presenter=presenter_class.__name__,
        )

        presenter = presenter_class(
            quant_data=quant_data,
            strategist_output=strategist_output,
            health=health,
        )

        return presenter.render()

    def render_system_error(self, health: DataHealthReport) -> WidgetResponse:
        """
        Render system error widget for UNAVAILABLE status.

        Args:
            health: DataHealthReport with error details

        Returns:
            WidgetResponse with SystemErrorWidget
        """
        from vestry.presentation.presenters.error_presenter import ErrorPresenter

        presenter = ErrorPresenter(health=health)
        return presenter.render()

    def render_onboarding(self, health: DataHealthReport) -> WidgetResponse:
        """
        Render onboarding widget for EMPTY status.

        Args:
            health: DataHealthReport with action_required

        Returns:
            WidgetResponse with OnboardingWidget
        """
        from vestry.presentation.presenters.onboarding_presenter import OnboardingPresenter

        presenter = OnboardingPresenter(health=health)
        return presenter.render()

    def render_with_health_routing(
        self,
        health: DataHealthReport,
        display_intent: str,
        quant_data: QuantReport | SpendingSimulationReport | None = None,
        strategist_output: dict[str, Any] | None = None,
    ) -> WidgetResponse:
        """
        Route based on health status first, then display_intent.

        This is the primary entry point for Pipeline integration.

        Args:
            health: DataHealthReport for routing decision
            display_intent: Semantic intent from Strategist
            quant_data: QuantReport or SpendingSimulationReport
            strategist_output: Full strategist output dict

        Returns:
            WidgetResponse based on health status or display_intent
        """
        match health.status:
            case DataHealthStatus.UNAVAILABLE:
                logger.info("presenter_router_unavailable", action="render_system_error")
                return self.render_system_error(health)

            case DataHealthStatus.EMPTY:
                logger.info("presenter_router_empty", action="render_onboarding")
                return self.render_onboarding(health)

            case DataHealthStatus.PARTIAL | DataHealthStatus.HEALTHY:
                # Normal routing with optional warning
                return self.route(
                    display_intent=display_intent,
                    quant_data=quant_data,
                    strategist_output=strategist_output,
                    health=health,
                )

            case _:
                # Unknown status - treat as error
                logger.warning("presenter_router_unknown_status", status=health.status)
                return self.render_system_error(health)


# Singleton instance for convenience
_router_instance: PresenterRouter | None = None


def get_presenter_router() -> PresenterRouter:
    """Get singleton PresenterRouter instance."""
    global _router_instance
    if _router_instance is None:
        _router_instance = PresenterRouter()
    return _router_instance

