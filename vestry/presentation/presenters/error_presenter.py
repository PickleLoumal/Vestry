"""
ErrorPresenter - Renders system error states gracefully.

Used when DataHealthStatus is UNAVAILABLE.
"""

from __future__ import annotations

from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    Section,
    SectionLayout,
    SystemErrorWidget,
    WidgetResponse,
)


class ErrorPresenter(BasePresenter):
    """
    Presenter for system error states.

    Renders a user-friendly error widget with recovery guidance.
    """

    def render(self) -> WidgetResponse:
        """Render system error widget."""
        # Extract error details from health report
        error_code = "DATA_UNAVAILABLE"
        message = "Unable to retrieve your financial data."
        action_required = None
        action_label = None
        action_href = None

        if self.health:
            if self.health.failed_sources:
                sources = ", ".join(self.health.failed_sources)
                message = f"Unable to connect to data sources: {sources}"

            if self.health.error_details.get("error"):
                # Add technical detail for debugging (could be hidden in production)
                message += f" ({self.health.error_details['error']})"

            action_required = self.health.user_action_required
            if action_required == "check_connection":
                action_label = "Check Connection"
                action_href = "/settings/connections"

        error_widget = SystemErrorWidget(
            code=error_code,
            message=message,
            action_required=action_required,
            action_label=action_label,
            action_href=action_href,
        )

        section = Section(
            id="error",
            layout="full",
            widgets=[error_widget],
        )

        return WidgetResponse(
            protocol_version="1.0",
            layout=SectionLayout(sections=[section]),
            health_warning=None,  # Error widget is self-explanatory
        )

