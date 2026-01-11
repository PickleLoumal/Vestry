"""
PresenterRouter - Routes Output Schema to Correct Presenter.

v4.0 Architecture:
- Routes based on ResponseType from taxonomy (not display_intent from Strategist)
- Strategist only generates content, UI routing is determined by taxonomy
- Consolidated presenters: GeneralPresenter handles most cases
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.logging import get_logger
from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.contracts import ResponseType
from vestry.presentation.schemas.widgets import WidgetResponse

if TYPE_CHECKING:
    from vestry.agents.quant.models import QuantReport, SpendingSimulationReport

logger = get_logger(__name__)


# =============================================================================
# Presenter Imports (lazy to avoid circular imports)
# =============================================================================


def _get_presenter_map_by_schema() -> dict[ResponseType, type[BasePresenter]]:
    """Lazily load presenter map based on ResponseType."""
    from vestry.presentation.presenters.error_presenter import ErrorPresenter
    from vestry.presentation.presenters.general_presenter import GeneralPresenter
    from vestry.presentation.presenters.onboarding_presenter import OnboardingPresenter
    from vestry.presentation.presenters.simulation_presenter import SimulationPresenter
    from vestry.presentation.presenters.tactical_presenter import TacticalPresenter

    return {
        ResponseType.TACTICAL_ACTION: TacticalPresenter,
        ResponseType.SIMULATION_MATRIX: SimulationPresenter,
        ResponseType.DEEP_CONTEXT: GeneralPresenter,  # Uses GeneralPresenter
        ResponseType.GENERAL_ADVICE: GeneralPresenter,
    }


class PresenterRouter:
    """
    Routes output_schema to the appropriate Presenter.

    v4.0 Architecture:
    - Uses ResponseType from taxonomy for routing (not display_intent)
    - Consolidated presenters: GeneralPresenter handles GENERAL_ADVICE and DEEP_CONTEXT
    - Health-based routing for error/onboarding states

    Usage:
        router = PresenterRouter()

        # Route based on output_schema from taxonomy
        response = router.route_by_schema(
            output_schema=ResponseType.TACTICAL_ACTION,
            quant_data=quant_report,
            strategist_output=strategist_result,
            health=health_report,
        )

        # Or handle health-based routing directly
        if health.is_critical():
            response = router.render_system_error(health)
    """

    def __init__(self):
        self._presenter_map: dict[ResponseType, type[BasePresenter]] | None = None

    @property
    def presenter_map(self) -> dict[ResponseType, type[BasePresenter]]:
        """Lazy-load presenter map."""
        if self._presenter_map is None:
            self._presenter_map = _get_presenter_map_by_schema()
        return self._presenter_map

    def route_by_schema(
        self,
        output_schema: ResponseType,
        quant_data: QuantReport | SpendingSimulationReport | None = None,
        strategist_output: dict[str, Any] | None = None,
        health: DataHealthReport | None = None,
    ) -> WidgetResponse:
        """
        Route to the correct presenter based on output_schema from taxonomy.

        Args:
            output_schema: ResponseType from taxonomy (e.g., ResponseType.TACTICAL_ACTION)
            quant_data: QuantReport or SpendingSimulationReport
            strategist_output: Full strategist output dict
            health: Optional DataHealthReport for warnings

        Returns:
            WidgetResponse from the selected presenter
        """
        # Import here to avoid circular imports
        from vestry.presentation.presenters.general_presenter import GeneralPresenter

        presenter_class = self.presenter_map.get(output_schema, GeneralPresenter)

        logger.info(
            "presenter_router_route_by_schema",
            output_schema=output_schema.value,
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
        output_schema: ResponseType,
        quant_data: QuantReport | SpendingSimulationReport | None = None,
        strategist_output: dict[str, Any] | None = None,
    ) -> WidgetResponse:
        """
        Route based on health status first, then output_schema.

        This is the primary entry point for Pipeline integration.

        Args:
            health: DataHealthReport for routing decision
            output_schema: ResponseType from taxonomy
            quant_data: QuantReport or SpendingSimulationReport
            strategist_output: Full strategist output dict

        Returns:
            WidgetResponse based on health status or output_schema
        """
        match health.status:
            case DataHealthStatus.UNAVAILABLE:
                logger.info("presenter_router_unavailable", action="render_system_error")
                return self.render_system_error(health)

            case DataHealthStatus.EMPTY:
                logger.info("presenter_router_empty", action="render_onboarding")
                return self.render_onboarding(health)

            case DataHealthStatus.PARTIAL | DataHealthStatus.HEALTHY:
                return self.route_by_schema(
                    output_schema=output_schema,
                    quant_data=quant_data,
                    strategist_output=strategist_output,
                    health=health,
                )

            case _:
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
