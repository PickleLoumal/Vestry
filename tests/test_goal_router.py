from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies import get_current_user
from vestry.presentation.dependencies.providers import get_quant_agent
from vestry.presentation.routers import goals


def _goal_app() -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: {"actor": "test-user"}
    app.include_router(goals.router, prefix="/goals")
    return app


def _goal_row(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": "goal-1",
        "title": "Keep runway above 5 months",
        "template_id": "runway_cash_reserve",
        "status": "active",
        "priority": "critical",
        "scope_type": "ledger",
        "scope_ref_id": None,
        "scope_value": None,
        "primary_metric": {
            "metric_id": "survival_runway.months",
            "operator": "gte",
            "target_value": 5,
            "unit": "months",
        },
        "guardrails": [],
        "linked_piggy_bank_id": None,
        "created_at": datetime(2026, 6, 6, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 6, 6, tzinfo=timezone.utc),
    }
    base.update(overrides)
    return base


def test_list_goals_supports_active_only(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    class _Repo:
        async def list(self, *, active_only: bool = False):
            calls.append({"active_only": active_only})
            return [_goal_row()]

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    client = TestClient(_goal_app())

    response = client.get(
        "/goals?active_only=true",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["goals"][0]["status"] == "active"
    assert calls == [{"active_only": True}]


def test_create_goal_returns_created_goal(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    class _Repo:
        async def create(self, payload):
            calls.append(payload)
            return _goal_row(id="goal-new", status="draft")

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    client = TestClient(_goal_app())

    response = client.post(
        "/goals",
        json={
            "title": "Keep runway above 5 months",
            "template_id": "runway_cash_reserve",
            "priority": "critical",
            "scope_type": "ledger",
            "primary_metric": {
                "metric_id": "survival_runway.months",
                "operator": "gte",
                "target_value": 5,
                "unit": "months",
            },
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json()["goal"]["id"] == "goal-new"
    assert response.json()["goal"]["status"] == "draft"
    assert calls[0]["title"] == "Keep runway above 5 months"


def test_patch_goal_can_pause_active_goal(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    class _Repo:
        async def update(self, goal_id: str, patch):
            calls.append({"goal_id": goal_id, "patch": patch})
            return _goal_row(id=goal_id, status="paused")

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    client = TestClient(_goal_app())

    response = client.patch(
        "/goals/goal-1",
        json={"status": "paused"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json()["goal"]["status"] == "paused"
    assert calls == [{"goal_id": "goal-1", "patch": {"status": "paused"}}]


def test_evaluate_goals_runs_quant_deepscan_and_returns_snapshots(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    class _QuantAgent:
        async def perform_deep_scan(self, **kwargs):
            calls.append({"deepscan": kwargs})
            return {
                "metrics": {"survival_runway": {"months": 5.4}},
                "meta": {"transactions_analyzed": 48},
            }

    class _EvaluationService:
        async def evaluate_active_goals(self, quant_report):
            calls.append({"quant_report": quant_report})
            return [
                {
                    "id": "snapshot-1",
                    "goal_id": "goal-1",
                    "status": "on_track",
                    "health_score": 100.0,
                    "primary_metric_value": {
                        "metric_id": "survival_runway.months",
                        "current_value": 5.4,
                    },
                    "guardrail_values": [],
                    "blockers": [],
                    "quant_meta": {"transactions_analyzed": 48},
                    "evaluated_at": "2026-06-06T00:00:00Z",
                    "created_at": "2026-06-06T00:00:00Z",
                }
            ]

    monkeypatch.setattr(
        goals,
        "_get_evaluation_service",
        lambda: _EvaluationService(),
        raising=False,
    )
    app = _goal_app()
    app.dependency_overrides[get_quant_agent] = lambda: _QuantAgent()
    client = TestClient(app)

    response = client.post(
        "/goals/evaluate",
        json={"cash_flow_months": 12},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["snapshots"][0]["status"] == "on_track"
    assert calls[0]["deepscan"]["cash_flow_months"] == 12
    assert calls[1]["quant_report"]["meta"]["transactions_analyzed"] == 48
