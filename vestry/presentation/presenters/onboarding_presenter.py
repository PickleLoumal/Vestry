"""
OnboardingPresenter - Renders new user guidance.

Used when DataHealthStatus is EMPTY (user has no transactions yet).
"""

from __future__ import annotations

from vestry.presentation.presenters.base import BasePresenter
from vestry.presentation.schemas.widgets import (
    OnboardingWidget,
    Section,
    SectionLayout,
    WidgetResponse,
)


class OnboardingPresenter(BasePresenter):
    """
    Presenter for new user onboarding.

    Renders step-by-step guidance to help users get started.
    """

    def render(self) -> WidgetResponse:
        """Render onboarding widget."""
        # Default onboarding steps
        steps = [
            {
                "title": "Connect Your Accounts",
                "description": "Link your bank accounts or import transactions from Firefly III.",
                "status": "pending",
            },
            {
                "title": "Import Transactions",
                "description": "Upload CSV files or sync with your financial services.",
                "status": "pending",
            },
            {
                "title": "Categorize Spending",
                "description": "Review and categorize your transactions for accurate insights.",
                "status": "pending",
            },
            {
                "title": "Set Financial Goals",
                "description": "Define your savings targets and budget limits.",
                "status": "pending",
            },
        ]

        # Determine CTA based on action_required
        cta_label = "Get Started"
        cta_href = "/settings/import"

        if self.health and self.health.user_action_required:
            action = self.health.user_action_required
            if action == "import_transactions":
                cta_label = "Import Transactions"
                cta_href = "/settings/import"
            elif action == "connect_bank_account":
                cta_label = "Connect Bank"
                cta_href = "/settings/connections"

        onboarding_widget = OnboardingWidget(
            title="Welcome to Vestry",
            steps=steps,
            current_step=0,
            cta_label=cta_label,
            cta_href=cta_href,
        )

        section = Section(
            id="onboarding",
            layout="full",
            widgets=[onboarding_widget],
        )

        return WidgetResponse(
            protocol_version="1.0",
            layout=SectionLayout(sections=[section]),
            health_warning=None,
        )

