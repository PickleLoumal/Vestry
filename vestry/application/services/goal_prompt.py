"""Compact active Goal context for chat planning."""

from __future__ import annotations

from typing import Any

from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.market.tools import MarketDataProvider
from vestry.orchestrator.prompts.fragments import ActiveGoalSummary
from vestry.orchestrator.runtime_context import get_runtime_user_id


class GoalPromptService:
    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        repository: Any | None = None,
    ) -> None:
        self._market_data_provider = market_data_provider
        self._repository_override = repository

    def _repository(self) -> Any:
        if self._repository_override is not None:
            return self._repository_override
        owner = get_runtime_user_id() or get_ledger_owner_user_id()
        return LedgerGoalRepository(
            market_data_provider=self._market_data_provider,
            owner_user_id=owner,
        )

    async def active_goal_summaries(self) -> tuple[ActiveGoalSummary, ...]:
        portfolio = await GoalAssessmentService(
            market_data_provider=self._market_data_provider,
            goal_repository=self._repository(),
        ).portfolio(lifecycle_states=("active", "paused"))
        return tuple(
            self._summary(row, as_of=str(portfolio["as_of"]))
            for row in portfolio["goals"]
        )

    @staticmethod
    def _summary(row: dict[str, Any], *, as_of: str) -> ActiveGoalSummary:
        definition = row["definition"]
        assessment = row.get("assessment") or {}
        enabled_factors = [
            factor
            for factor in definition["factors"]
            if bool(factor.get("enabled", True))
        ]
        weakest_rule_id = assessment.get("weakest_factor_rule_id")
        weakest_factor_key = next(
            (
                factor["metric_key"]
                for factor in enabled_factors
                if factor["id"] == weakest_rule_id
            ),
            None,
        )
        return ActiveGoalSummary(
            title=definition["title"],
            priority=definition["priority"],
            lifecycle_state=str(row["lifecycle_state"]),
            factor_monitoring=bool(enabled_factors),
            health_status=(
                str(assessment.get("health") or "unknown") if enabled_factors else None
            ),
            availability=(
                str(assessment.get("availability") or "unavailable")
                if enabled_factors
                else None
            ),
            funding_status=(
                str(row["funding"].get("status") or "") or None
                if isinstance(row.get("funding"), dict)
                else None
            ),
            weakest_factor_key=weakest_factor_key,
            scope="ledger",
            enabled_factor_keys=tuple(
                str(factor["metric_key"]) for factor in enabled_factors
            ),
            as_of=str(assessment.get("data_as_of") or as_of),
        )
