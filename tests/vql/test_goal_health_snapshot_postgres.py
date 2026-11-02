"""Historical VQL reads materialize and reuse closed-period snapshots."""

import os
from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import session_scope
from vestry.ledger.models import GoalAssessmentSnapshotModel
from vestry.ledger.repositories.goal import LedgerGoalRepository

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "view", ["health", "health_factors", "health_rules", "health_inputs"]
)
async def test_goal_health_query_commits_and_reuses_snapshots(
    card_case, monkeypatch, view
):
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 11, 2),
    )
    provider = card_case["transactions"]._market_data_provider
    goal = await LedgerGoalRepository(market_data_provider=provider).create(
        {
            "idempotency_key": str(uuid4()),
            "definition": {
                "title": "Synthetic net worth target",
                "effective_from": "2026-09-01",
                "factors": [
                    {
                        "metric_key": "net_worth",
                        "window": {"kind": "current_position"},
                        "direction": "at_least",
                        "healthy_boundary": "5000",
                        "critical_boundary": "1000",
                        "presentation_role": "primary",
                        "health_effect": "required",
                    }
                ],
            },
        }
    )
    engine = build_domain_engine(provider)
    query = {
        "queries": [
            {
                "name": "history",
                "domain": "goal",
                "view": view,
                "parameters": {
                    "goal_ids": [goal["id"]],
                    "start_date": "2026-09-30",
                    "end_date": "2026-10-31",
                    "include_partial": False,
                },
            }
        ]
    }

    async def saved_ids():
        # A separate transaction proves the query committed its projection.
        async with session_scope() as session:
            return set(
                await session.scalars(
                    select(GoalAssessmentSnapshotModel.id).where(
                        GoalAssessmentSnapshotModel.goal_id == UUID(goal["id"])
                    )
                )
            )

    assert not await saved_ids()
    result = await engine.execute(query)
    assert result["items"]["history"]["row_count"] > 0
    first = await saved_ids()
    assert len(first) == 2
    again = await engine.execute(query)
    assert (
        again["items"]["history"]["row_count"]
        == result["items"]["history"]["row_count"]
    )
    assert await saved_ids() == first
