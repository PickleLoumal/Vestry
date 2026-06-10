from __future__ import annotations

from vestry.application.services.goal_evaluation import GoalEvaluationService


class _Repo:
    def __init__(self) -> None:
        self.snapshots: list[tuple[str, dict]] = []

    async def list(self, *, active_only: bool = False):
        assert active_only is False
        return [
            {
                "id": "goal-runway",
                "primary_metric": {
                    "metric_id": "survival_runway.months",
                    "operator": "gte",
                    "target_value": 5,
                },
                "guardrails": [],
            }
        ]

    async def create_evaluation_snapshot(self, goal_id: str, payload: dict):
        self.snapshots.append((goal_id, payload))
        return {"id": "snapshot-1", "goal_id": goal_id, **payload}


async def test_goal_evaluation_service_evaluates_visible_goals_and_persists_snapshots():
    repo = _Repo()
    service = GoalEvaluationService(repository=repo)

    snapshots = await service.evaluate_active_goals(
        {
            "metrics": {"survival_runway": {"months": 5.4}},
            "meta": {"transactions_analyzed": 48},
        }
    )

    assert len(snapshots) == 1
    assert snapshots[0]["status"] == "on_track"
    assert repo.snapshots[0][0] == "goal-runway"
    assert repo.snapshots[0][1]["primary_metric_value"]["current_value"] == 5.4
    assert repo.snapshots[0][1]["quant_meta"] == {"transactions_analyzed": 48}
