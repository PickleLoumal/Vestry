"""Application service for evaluating active goals."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from vestry.application.services.goal_evaluator import GoalEvaluator
from vestry.ledger.repositories.goal import LedgerGoalRepository


class GoalEvaluationService:
    """Evaluate visible goals and persist evaluation snapshots."""

    def __init__(
        self,
        *,
        repository: Any | None = None,
        evaluator: GoalEvaluator | None = None,
    ) -> None:
        self._repository = repository or LedgerGoalRepository()
        self._evaluator = evaluator or GoalEvaluator()

    async def evaluate_active_goals(self, quant_report: Any) -> list[dict[str, Any]]:
        goals = await self._repository.list(active_only=False)
        snapshots: list[dict[str, Any]] = []
        for goal in goals:
            if goal.get("kind", "quantified") != "quantified":
                continue
            goal_id = str(goal.get("id") or "").strip()
            if not goal_id:
                continue
            evaluation = self._evaluator.evaluate(goal, quant_report)
            snapshot = await self._repository.create_evaluation_snapshot(
                goal_id,
                asdict(evaluation),
            )
            if snapshot is not None:
                snapshots.append(snapshot)
        return snapshots
