from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import GoalEvaluationSnapshotModel, GoalModel
from vestry.ledger.repositories.goal import LedgerGoalRepository


def _goal_model(**overrides):
    base = {
        "id": uuid4(),
        "ledger_id": uuid4(),
        "title": "Keep runway above 5 months",
        "template_id": "runway_cash_reserve",
        "kind": "quantified",
        "status": "active",
        "priority": "critical",
        "scope_type": "ledger",
        "scope_ref_id": None,
        "scope_value": None,
        "primary_metric": {
            "metric_id": "survival_runway.months",
            "operator": "gte",
            "target_value": 5,
        },
        "guardrails": [],
        "target_date": date(2026, 12, 31),
        "metadata_json": {"source": "chat"},
        "created_at": datetime(2026, 6, 6, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 6, 6, tzinfo=timezone.utc),
    }
    base.update(overrides)
    return GoalModel(**base)


def test_goal_repository_to_dict_serializes_goal_row() -> None:
    row = _goal_model()

    result = LedgerGoalRepository._to_dict(row)

    assert result["id"] == str(row.id)
    assert result["template_id"] == "runway_cash_reserve"
    assert result["target_date"] == "2026-12-31"
    assert result["metadata"] == {"source": "chat"}
    assert result["primary_metric"]["target_value"] == 5


@pytest.mark.asyncio
async def test_goal_repository_create_persists_goal_model(monkeypatch) -> None:
    ledger_id = uuid4()
    added: list[GoalModel] = []

    class _Session:
        def add(self, row):
            added.append(row)

        async def flush(self):
            for row in added:
                row.id = uuid4()
                row.ledger_id = ledger_id
                row.created_at = datetime(2026, 6, 6, tzinfo=timezone.utc)
                row.updated_at = datetime(2026, 6, 6, tzinfo=timezone.utc)

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerGoalRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.create(
        {
            "title": "Keep runway above 5 months",
            "template_id": "runway_cash_reserve",
            "status": "draft",
            "priority": "critical",
            "scope_type": "ledger",
            "primary_metric": {
                "metric_id": "survival_runway.months",
                "operator": "gte",
                "target_value": 5,
            },
            "metadata": {"source": "chat"},
        }
    )

    assert len(added) == 1
    assert added[0].title == "Keep runway above 5 months"
    assert added[0].metadata_json == {"source": "chat"}
    assert result["id"] == str(added[0].id)


@pytest.mark.asyncio
async def test_goal_repository_update_rejects_unknown_fields() -> None:
    repo = LedgerGoalRepository()

    with pytest.raises(ValueError, match="Unsupported goal fields"):
        await repo.update(str(uuid4()), {"ledger_id": str(uuid4())})


@pytest.mark.asyncio
async def test_goal_repository_update_refreshes_row_before_serializing(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    row = _goal_model(id=uuid4(), ledger_id=ledger_id, status="draft")
    refreshed: list[GoalModel] = []

    class _Session:
        async def get(self, _model, _id):
            return row

        async def flush(self):
            row.updated_at = None

        async def refresh(self, refreshed_row):
            refreshed.append(refreshed_row)
            refreshed_row.updated_at = datetime(2026, 6, 7, tzinfo=timezone.utc)

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerGoalRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.update(str(row.id), {"status": "active"})

    assert row.status == "active"
    assert refreshed == [row]
    assert result is not None
    assert result["status"] == "active"
    assert result["updated_at"] == datetime(2026, 6, 7, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_archived_savings_goal_cannot_be_reactivated(monkeypatch) -> None:
    ledger_id = uuid4()
    row = _goal_model(
        ledger_id=ledger_id,
        kind="savings",
        status="archived",
        primary_metric=None,
        guardrails=[],
    )

    class _Session:
        async def get(self, _model, _id):
            return row

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerGoalRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="cannot be reactivated"):
        await repo.update(str(row.id), {"status": "active"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "patch",
    [
        {
            "primary_metric": {
                "metric_id": "survival_runway.months",
                "operator": "gte",
                "target_value": 5,
            }
        },
        {"guardrails": []},
    ],
)
async def test_savings_goal_rejects_quantified_metric_patch(
    monkeypatch,
    patch: dict[str, object],
) -> None:
    ledger_id = uuid4()
    row = _goal_model(
        ledger_id=ledger_id,
        kind="savings",
        primary_metric=None,
        guardrails=[],
    )

    class _Session:
        async def get(self, _model, _id):
            return row

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerGoalRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="derive progress"):
        await repo.update(str(row.id), patch)


def test_goal_repository_snapshot_to_dict_serializes_evaluation_row() -> None:
    goal_id = uuid4()
    ledger_id = uuid4()
    row = GoalEvaluationSnapshotModel(
        id=uuid4(),
        goal_id=goal_id,
        ledger_id=ledger_id,
        evaluated_at=datetime(2026, 6, 6, tzinfo=timezone.utc),
        primary_metric_value={
            "metric_id": "survival_runway.months",
            "current_value": 5.4,
        },
        guardrail_values=[
            {"metric_id": "savings_rate_percent", "current_value": 22.5}
        ],
        health_score=100,
        status="on_track",
        blockers=[],
        quant_meta={"transactions_analyzed": 48},
        created_at=datetime(2026, 6, 6, tzinfo=timezone.utc),
    )

    result = LedgerGoalRepository._snapshot_to_dict(row)

    assert result["id"] == str(row.id)
    assert result["goal_id"] == str(goal_id)
    assert result["health_score"] == 100.0
    assert result["status"] == "on_track"
    assert result["quant_meta"] == {"transactions_analyzed": 48}


@pytest.mark.asyncio
async def test_goal_repository_create_evaluation_snapshot_persists_model(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _goal_model(ledger_id=ledger_id)
    added: list[GoalEvaluationSnapshotModel] = []

    class _Session:
        async def get(self, model, row_id):
            assert model is GoalModel
            assert row_id == goal.id
            return goal

        def add(self, row):
            added.append(row)

        async def flush(self):
            for row in added:
                row.id = uuid4()
                row.evaluated_at = datetime(2026, 6, 6, tzinfo=timezone.utc)
                row.created_at = datetime(2026, 6, 6, tzinfo=timezone.utc)

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerGoalRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.create_evaluation_snapshot(
        str(goal.id),
        {
            "primary_metric_value": {
                "metric_id": "survival_runway.months",
                "current_value": 5.4,
            },
            "guardrail_values": [],
            "health_score": 100.0,
            "status": "on_track",
            "blockers": [],
            "quant_meta": {"transactions_analyzed": 48},
        },
    )

    assert len(added) == 1
    assert added[0].goal_id == goal.id
    assert added[0].ledger_id == ledger_id
    assert added[0].primary_metric_value["current_value"] == 5.4
    assert result["status"] == "on_track"
