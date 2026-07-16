from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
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
        "created_at": datetime(2026, 6, 6, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 6, 6, tzinfo=timezone.utc),
    }
    base.update(overrides)
    return base


def _savings_goal_row(**overrides: Any) -> dict[str, Any]:
    base = _goal_row(
        title="Japan trip",
        kind="savings",
        template_id="savings_goal",
        primary_metric=None,
        savings={
            "funding_mode": "virtual",
            "funding_account": {
                "id": "goal-account",
                "name": "Japan trip savings",
                "currency_code": "HKD",
                "is_virtual": True,
                "current_balance": 5000,
            },
            "target_amount": 20000,
            "current_amount": 5000,
            "percentage": 25,
            "funded": False,
            "source_breakdown": [],
        },
    )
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


def test_preview_cross_currency_goal_contribution_returns_system_quote(
    monkeypatch,
) -> None:
    calls: list[dict[str, Any]] = []

    class _Repo:
        async def get_by_id(self, goal_id: str):
            calls.append({"goal_id": goal_id})
            return _savings_goal_row()

    class _AccountRepo:
        async def get_account_by_id(self, account_id: str):
            calls.append({"account_id": account_id})
            return {
                "id": account_id,
                "name": "USD current account",
                "type": "asset",
                "currency_code": "USD",
                "current_balance": 5000,
            }

    class _FxService:
        async def get_rate(
            self,
            from_currency: str,
            to_currency: str,
            *,
            as_of: date,
        ):
            calls.append(
                {
                    "from_currency": from_currency,
                    "to_currency": to_currency,
                    "as_of": as_of,
                }
            )
            return Decimal("7.81234")

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    monkeypatch.setattr(
        goals,
        "_get_account_repository",
        lambda: _AccountRepo(),
        raising=False,
    )
    monkeypatch.setattr(
        goals,
        "_get_fx_service",
        lambda: _FxService(),
        raising=False,
    )
    monkeypatch.setattr(
        goals,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )
    client = TestClient(_goal_app())

    response = client.post(
        "/goals/goal-1/contributions/preview",
        json={"source_account_id": "account-usd", "amount": 1000},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "direction": "contribution",
        "source_account_id": "account-usd",
        "source_account_name": "USD current account",
        "source_currency": "USD",
        "destination_account_id": "goal-account",
        "destination_account_name": "Japan trip savings",
        "destination_currency": "HKD",
        "source_amount": 1000.0,
        "system_fx_rate": 7.81234,
        "estimated_settled_amount": 7812.34,
        "is_cross_currency": True,
        "requires_settlement_confirmation": True,
        "rate_source": "ledger_fx",
    }
    assert calls == [
        {"goal_id": "goal-1"},
        {"account_id": "account-usd"},
        {
            "from_currency": "USD",
            "to_currency": "HKD",
            "as_of": date(2026, 7, 16),
        },
    ]


def test_preview_same_currency_goal_release_uses_identity_rate(monkeypatch) -> None:
    class _Repo:
        async def get_by_id(self, goal_id: str):
            return _savings_goal_row(id=goal_id)

    class _AccountRepo:
        async def get_account_by_id(self, account_id: str):
            return {
                "id": account_id,
                "name": "HKD current account",
                "type": "asset",
                "currency_code": "HKD",
            }

    class _UnexpectedFxService:
        async def get_rate(self, *_args):
            raise AssertionError("same-currency preview must not request an FX quote")

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    monkeypatch.setattr(
        goals,
        "_get_account_repository",
        lambda: _AccountRepo(),
        raising=False,
    )
    monkeypatch.setattr(
        goals,
        "_get_fx_service",
        lambda: _UnexpectedFxService(),
        raising=False,
    )
    client = TestClient(_goal_app())

    response = client.post(
        "/goals/goal-1/releases/preview",
        json={"destination_account_id": "account-hkd", "amount": 250.12},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["direction"] == "release"
    assert body["source_currency"] == "HKD"
    assert body["destination_currency"] == "HKD"
    assert body["system_fx_rate"] == 1.0
    assert body["estimated_settled_amount"] == 250.12
    assert body["is_cross_currency"] is False
    assert body["requires_settlement_confirmation"] is False
    assert body["rate_source"] == "identity"


def test_goal_contribution_confirmation_forwards_user_fx_override(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    class _Repo:
        async def contribute(self, goal_id: str, payload: dict[str, Any]):
            calls.append({"goal_id": goal_id, "payload": payload})
            return {
                "goal": _savings_goal_row(id=goal_id),
                "transaction": {"id": "tx-1"},
            }

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    client = TestClient(_goal_app())

    response = client.post(
        "/goals/goal-1/contributions",
        json={
            "source_account_id": "account-usd",
            "amount": 1000,
            "settled_amount": 7800,
            "executed_fx_rate": 7.8,
            "idempotency_key": "goal-fund-0001",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert calls == [
        {
            "goal_id": "goal-1",
            "payload": {
                "source_account_id": "account-usd",
                "amount": 1000.0,
                "settled_amount": 7800.0,
                "executed_fx_rate": 7.8,
                "idempotency_key": "goal-fund-0001",
            },
        }
    ]


def test_archive_preview_for_existing_goal_has_no_return_legs(monkeypatch) -> None:
    class _Repo:
        async def get_by_id(self, goal_id: str):
            return _savings_goal_row(
                id=goal_id,
                savings={
                    "funding_mode": "existing",
                    "funding_account": {
                        "id": "account-existing-savings",
                        "name": "HSBC Savings",
                        "currency_code": "HKD",
                        "is_virtual": False,
                        "current_balance": 7000,
                    },
                    "target_amount": None,
                    "current_amount": 7000,
                    "percentage": None,
                    "funded": False,
                    "source_breakdown": [],
                },
            )

    class _UnexpectedAccountRepo:
        async def get_account_by_id(self, _account_id: str):
            raise AssertionError("existing-mode archive must not return funds")

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    monkeypatch.setattr(
        goals,
        "_get_account_repository",
        lambda: _UnexpectedAccountRepo(),
        raising=False,
    )
    client = TestClient(_goal_app())

    response = client.post(
        "/goals/goal-1/archive/preview",
        json={},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "funding_mode": "existing",
        "current_amount": 7000.0,
        "currency": "HKD",
        "can_archive": True,
        "return_legs": [],
        "blockers": [],
    }


def test_archive_preview_quotes_virtual_multi_source_return_legs(monkeypatch) -> None:
    calls: list[dict[str, str]] = []

    class _Repo:
        async def get_by_id(self, goal_id: str):
            return _savings_goal_row(
                id=goal_id,
                savings={
                    "funding_mode": "virtual",
                    "funding_account": {
                        "id": "goal-account",
                        "name": "Emergency fund",
                        "currency_code": "HKD",
                        "is_virtual": True,
                        "current_balance": 1000,
                    },
                    "target_amount": None,
                    "current_amount": 1000,
                    "percentage": None,
                    "funded": False,
                    "source_breakdown": [
                        {
                            "source_id": "source-usd",
                            "account_id": "account-usd",
                            "account_name": "USD current",
                            "contributed_amount": 600,
                            "outstanding_amount": 600,
                        },
                        {
                            "source_id": "source-hkd",
                            "account_id": "account-hkd",
                            "account_name": "HKD current",
                            "contributed_amount": 400,
                            "outstanding_amount": 400,
                        },
                    ],
                },
            )

    class _AccountRepo:
        async def get_account_by_id(self, account_id: str):
            calls.append({"account_id": account_id})
            accounts = {
                "account-usd": {
                    "id": "account-usd",
                    "name": "USD current",
                    "type": "asset",
                    "currency_code": "USD",
                },
                "account-hkd": {
                    "id": "account-hkd",
                    "name": "HKD current",
                    "type": "asset",
                    "currency_code": "HKD",
                },
            }
            return accounts.get(account_id)

    class _FxService:
        async def get_rate(
            self,
            from_currency: str,
            to_currency: str,
            *,
            as_of: date,
        ):
            calls.append(
                {
                    "from_currency": from_currency,
                    "to_currency": to_currency,
                    "as_of": as_of,
                }
            )
            return Decimal("0.128")

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    monkeypatch.setattr(
        goals,
        "_get_account_repository",
        lambda: _AccountRepo(),
        raising=False,
    )
    monkeypatch.setattr(
        goals,
        "_get_fx_service",
        lambda: _FxService(),
        raising=False,
    )
    monkeypatch.setattr(
        goals,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )
    client = TestClient(_goal_app())

    response = client.post(
        "/goals/goal-1/archive/preview",
        json={},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["funding_mode"] == "virtual"
    assert body["current_amount"] == 1000.0
    assert body["currency"] == "HKD"
    assert body["can_archive"] is True
    assert body["blockers"] == []
    assert body["return_legs"] == [
        {
            "source_id": "source-usd",
            "original_account_id": "account-usd",
            "original_account_name": "USD current",
            "destination_account_id": "account-usd",
            "destination_account_name": "USD current",
            "source_amount": 600.0,
            "source_currency": "HKD",
            "destination_currency": "USD",
            "system_fx_rate": 0.128,
            "estimated_settled_amount": 76.8,
            "is_cross_currency": True,
            "requires_replacement": False,
        },
        {
            "source_id": "source-hkd",
            "original_account_id": "account-hkd",
            "original_account_name": "HKD current",
            "destination_account_id": "account-hkd",
            "destination_account_name": "HKD current",
            "source_amount": 400.0,
            "source_currency": "HKD",
            "destination_currency": "HKD",
            "system_fx_rate": 1.0,
            "estimated_settled_amount": 400.0,
            "is_cross_currency": False,
            "requires_replacement": False,
        },
    ]
    assert calls == [
        {"account_id": "account-usd"},
        {
            "from_currency": "HKD",
            "to_currency": "USD",
            "as_of": date(2026, 7, 16),
        },
        {"account_id": "account-hkd"},
    ]


def test_archive_preview_requires_deleted_source_replacement(monkeypatch) -> None:
    calls: list[str] = []

    class _Repo:
        async def get_by_id(self, goal_id: str):
            return _savings_goal_row(
                id=goal_id,
                savings={
                    "funding_mode": "virtual",
                    "funding_account": {
                        "id": "goal-account",
                        "name": "Emergency fund",
                        "currency_code": "HKD",
                        "is_virtual": True,
                        "current_balance": 500,
                    },
                    "target_amount": None,
                    "current_amount": 500,
                    "percentage": None,
                    "funded": False,
                    "source_breakdown": [
                        {
                            "source_id": "source-deleted",
                            "account_id": None,
                            "account_name": "Closed bank account",
                            "contributed_amount": 500,
                            "outstanding_amount": 500,
                        }
                    ],
                },
            )

    class _AccountRepo:
        async def get_account_by_id(self, account_id: str):
            calls.append(account_id)
            if account_id != "account-replacement":
                return None
            return {
                "id": account_id,
                "name": "Replacement USD account",
                "type": "asset",
                "currency_code": "USD",
            }

    class _FxService:
        async def get_rate(
            self,
            from_currency: str,
            to_currency: str,
            *,
            as_of: date,
        ):
            assert (from_currency, to_currency) == ("HKD", "USD")
            assert as_of == date(2026, 7, 16)
            return Decimal("0.125")

    monkeypatch.setattr(goals, "_get_repository", lambda: _Repo(), raising=False)
    monkeypatch.setattr(
        goals,
        "_get_account_repository",
        lambda: _AccountRepo(),
        raising=False,
    )
    monkeypatch.setattr(
        goals,
        "_get_fx_service",
        lambda: _FxService(),
        raising=False,
    )
    monkeypatch.setattr(
        goals,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )
    client = TestClient(_goal_app())

    blocked_response = client.post(
        "/goals/goal-1/archive/preview",
        json={},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert blocked_response.status_code == 200
    blocked = blocked_response.json()
    assert blocked["can_archive"] is False
    assert blocked["blockers"] == [
        "Choose a replacement account for Closed bank account."
    ]
    assert blocked["return_legs"][0]["source_id"] == "source-deleted"
    assert blocked["return_legs"][0]["original_account_id"] is None
    assert blocked["return_legs"][0]["requires_replacement"] is True
    assert calls == []

    replacement_response = client.post(
        "/goals/goal-1/archive/preview",
        json={"replacement_account_ids": {"source-deleted": "account-replacement"}},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert replacement_response.status_code == 200
    replacement = replacement_response.json()
    assert replacement["can_archive"] is True
    assert replacement["blockers"] == []
    assert replacement["return_legs"][0] == {
        "source_id": "source-deleted",
        "original_account_id": None,
        "original_account_name": "Closed bank account",
        "destination_account_id": "account-replacement",
        "destination_account_name": "Replacement USD account",
        "source_amount": 500.0,
        "source_currency": "HKD",
        "destination_currency": "USD",
        "system_fx_rate": 0.125,
        "estimated_settled_amount": 62.5,
        "is_cross_currency": True,
        "requires_replacement": False,
    }
    assert calls == ["account-replacement"]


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
