"""Active goal summaries for chat prompt guardrails."""

from __future__ import annotations

from typing import Any

from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.orchestrator.prompts.fragments import ActiveGoalSummary

_OPERATOR_SYMBOL = {
    "gte": ">=",
    "lte": "<=",
    "eq": "=",
}


class GoalPromptService:
    """Build compact active-goal summaries for the Strategist prompt."""

    def __init__(self, repository: Any | None = None) -> None:
        self._repository = repository or LedgerGoalRepository()

    async def active_goal_summaries(self) -> tuple[ActiveGoalSummary, ...]:
        rows = await self._repository.list(active_only=True)
        return tuple(self._summary_from_row(row) for row in rows)

    @classmethod
    def _summary_from_row(cls, row: dict[str, Any]) -> ActiveGoalSummary:
        guardrails = tuple(
            cls._metric_target_text(item)
            for item in row.get("guardrails") or []
            if isinstance(item, dict) and item.get("enabled", True) is True
        )
        return ActiveGoalSummary(
            title=str(row.get("title") or "Untitled goal"),
            priority=str(row.get("priority") or "standard"),
            scope=cls._scope_text(row),
            primary_metric=cls._metric_target_text(row.get("primary_metric") or {}),
            current_status=cls._current_status(row),
            guardrails=guardrails,
        )

    @staticmethod
    def _scope_text(row: dict[str, Any]) -> str:
        scope_type = str(row.get("scope_type") or "ledger")
        scope_ref_id = row.get("scope_ref_id")
        scope_value = row.get("scope_value")
        if scope_ref_id:
            return f"{scope_type}:{scope_ref_id}"
        if scope_value:
            return f"{scope_type}:{scope_value}"
        return scope_type

    @staticmethod
    def _metric_target_text(metric: dict[str, Any]) -> str:
        metric_id = str(metric.get("metric_id") or "unknown_metric")
        operator = _OPERATOR_SYMBOL.get(str(metric.get("operator") or "gte"), ">=")
        target_value = metric.get("target_value")
        unit = str(metric.get("unit") or "").strip()
        text = f"{metric_id} {operator} {target_value}"
        if unit:
            text += f" {unit}"
        return text

    @staticmethod
    def _current_status(row: dict[str, Any]) -> str:
        latest = row.get("latest_snapshot")
        if isinstance(latest, dict):
            status = str(latest.get("status") or "").strip()
            if status:
                return status
        return "not_evaluated"
