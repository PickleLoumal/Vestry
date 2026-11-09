"""Native Goal facts retain independent business and recorded revision times."""

import os
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
from vestry.ledger.models import GoalDefinitionRevisionModel
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.postgres_relations import PostgresRelations
from vestry.vql.observation_storage import observation_records

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


def definition(title, effective, target=None, monthly=None):
    return {
        "title": title,
        "effective_from": effective,
        "factors": []
        if target
        else [
            {
                "metric_key": "monthly_income",
                "window": {"kind": "trailing_months", "months": 3},
                "direction": "at_least",
                "healthy_boundary": "1000",
                "critical_boundary": "500",
                "presentation_role": "primary",
                "health_effect": "required",
            }
        ],
        "funding_plan": {
            "currency": "HKD",
            "target_amount": target,
            **(
                {
                    "monthly_contribution": monthly,
                    "start_date": "2026-07-01",
                    "target_date": "2027-07-01",
                }
                if monthly
                else {}
            ),
        }
        if target
        else None,
    }


async def test_goal_definition_valid_and_known_times_and_plan_quantities(
    card_case, monkeypatch
):
    provider = card_case["transactions"]._market_data_provider
    repo = LedgerGoalRepository(market_data_provider=provider)
    first = await repo.create(
        {
            "idempotency_key": str(uuid4()),
            "definition": definition("First", "2026-07-01", "1200", "100"),
        }
    )
    second = await repo.create_definition_revision(
        first["id"],
        definition("Second", "2026-09-01", "2400", "200"),
        idempotency_key=str(uuid4()),
    )
    third = await repo.create_definition_revision(
        first["id"],
        definition("Corrected", "2026-09-01", "3600", "300"),
        idempotency_key=str(uuid4()),
    )
    async with session_scope() as session:
        versions = (
            await session.scalars(
                select(GoalDefinitionRevisionModel)
                .where(GoalDefinitionRevisionModel.goal_id == UUID(first["id"]))
                .order_by(GoalDefinitionRevisionModel.revision_number)
            )
        ).all()
    t1, t2, t3 = [v.recorded_at for v in versions]
    assert t1 < t2 < t3

    def forbidden(*_args, **_kwargs):
        raise AssertionError(
            "Definition facts must not expand health/funding state or stage rows"
        )

    monkeypatch.setattr(GoalAssessmentService, "portfolio", forbidden)
    monkeypatch.setattr(LedgerGoalRepository, "list", forbidden)
    monkeypatch.setattr(PostgresRelations, "bind_values", forbidden)
    engine = build_domain_engine(provider)

    async def query(day, known_at=None):
        return await engine.execute(
            {
                "queries": [
                    {
                        "name": "facts",
                        "domain": "goal",
                        "view": "definitions",
                        "parameters": {
                            "as_of": day,
                            "known_at": known_at.isoformat() if known_at else None,
                            "goal_ids": [first["id"]],
                        },
                    }
                ]
            }
        )

    for day, known, expected in [
        ("2026-06-30", None, None),
        ("2026-08-01", t3, first),
        ("2026-09-01", t1, first),
        ("2026-09-01", t2, second),
        ("2026-09-01", t3, third),
        ("2026-09-01", None, third),
        ("2026-09-01", t1 - timedelta(microseconds=1), None),
    ]:
        result = await query(day, known)
        rows = scalar_datasets(result)["facts"]["rows"]
        if expected is None:
            assert rows == []
            continue
        assert len(rows) == 1
        assert rows[0]["definition.id"] == expected["definition"]["id"]
        assert rows[0]["definition.title"] == expected["definition"]["title"]
        assert_proof(result, "facts")
        by_field = {
            o["locator"].rsplit(".", 1)[-1]: o
            for o in observation_records(result)
            if o.get("numeric_value") is not None
        }
        assert by_field["monthly_contribution"]["per_unit"] == "month"
        assert by_field["monthly_contribution"]["currency"] == "HKD"
        assert by_field["target_amount"].get("per_unit") is None

    result = await engine.execute(
        {
            "queries": [
                {
                    "name": "facts",
                    "domain": "goal",
                    "view": "definitions",
                    "parameters": {"as_of": "2026-09-01", "known_at": t2.isoformat()},
                }
            ],
            "views": [
                {
                    "name": "selected",
                    "source": "facts",
                    "where": [
                        {
                            "field": "definition.funding_plan.target_amount",
                            "op": "gt",
                            "value": "2000",
                        }
                    ],
                    "columns": [
                        "definition.title",
                        "definition.funding_plan.monthly_contribution",
                        "definition.funding_plan.currency",
                    ],
                }
            ],
            "outputs": ["selected"],
        }
    )
    rows = scalar_datasets(result)["selected"]["rows"]
    assert len(rows) == 1 and rows[0]["definition.title"] == "Second"
    assert Decimal(rows[0]["definition.funding_plan.monthly_contribution"]) == 200
    assert_proof(result, "selected")


async def test_absent_funding_plan_remains_a_null_struct(card_case):
    provider = card_case["transactions"]._market_data_provider
    goal = await LedgerGoalRepository(market_data_provider=provider).create(
        {
            "idempotency_key": str(uuid4()),
            "definition": definition("No plan", "2026-07-01"),
        }
    )
    result = await build_domain_engine(provider).execute(
        {
            "queries": [
                {
                    "name": "facts",
                    "domain": "goal",
                    "view": "definitions",
                    "parameters": {"as_of": "2026-09-01", "goal_ids": [goal["id"]]},
                }
            ],
            "views": [
                {
                    "name": "selected",
                    "source": "facts",
                    "columns": [
                        "id",
                        "definition.funding_plan",
                        "definition.funding_plan.target_amount",
                    ],
                }
            ],
            "outputs": ["selected"],
        }
    )
    row = scalar_datasets(result)["selected"]["rows"][0]
    assert row["definition.funding_plan"] is None
    assert row["definition.funding_plan.target_amount"] is None
    assert_proof(result, "selected")


async def test_goal_views_share_current_universe_without_losing_archived_definitions(
    card_case,
):
    provider = card_case["transactions"]._market_data_provider
    repo = LedgerGoalRepository(market_data_provider=provider)
    goals = {}
    for state in ("active", "paused", "archived"):
        goal = await repo.create(
            {
                "idempotency_key": str(uuid4()),
                "definition": definition(state, "2026-07-01"),
            }
        )
        if state != "active":
            await repo.transition_lifecycle(
                goal["id"], to_state=state, idempotency_key=str(uuid4())
            )
        goals[state] = goal["id"]
    engine = build_domain_engine(provider)

    async def query(states=None):
        return await engine.execute(
            {
                "queries": [
                    {
                        "name": view,
                        "domain": "goal",
                        "view": view,
                        "parameters": {
                            **({"as_of": "2026-09-01"} if view != "default" else {}),
                            **(
                                {"lifecycle_states": states}
                                if states is not None
                                else {}
                            ),
                        },
                    }
                    for view in ("default", "definitions", "rules")
                ],
                "views": [
                    {
                        "name": "selected",
                        "source": "default",
                        "columns": ["id", "lifecycle_state", "definition.title"],
                    }
                ],
                "outputs": ["selected", "definitions", "rules"],
            }
        )

    for states in (None, ["archived"], []):
        bundle = await query(states)
        expected = {
            goals[state]
            for state in (states if states is not None else ["active", "paused"])
        }
        rows = scalar_datasets(bundle)
        for name, key in (
            ("selected", "id"),
            ("definitions", "id"),
            ("rules", "goal_id"),
        ):
            assert {row[key] for row in rows[name]["rows"]} == expected
            assert {row["lifecycle_state"] for row in rows[name]["rows"]} == (
                set(states) if states is not None else {"active", "paused"}
            )
            if expected:
                assert_proof(bundle, name)


async def test_same_transaction_revision_order_applies_to_definitions_and_rules(
    card_case,
):
    provider = card_case["transactions"]._market_data_provider
    repo = LedgerGoalRepository(market_data_provider=provider)
    async with session_scope() as session:
        with ledger_unit_of_work_scope(session):
            first = await repo.create(
                {
                    "idempotency_key": str(uuid4()),
                    "definition": definition("First rules", "2026-07-01"),
                }
            )
            await repo.create_definition_revision(
                first["id"],
                definition("Second rules", "2026-09-01"),
                idempotency_key=str(uuid4()),
            )
            latest = await repo.create_definition_revision(
                first["id"],
                definition("Corrected rules", "2026-09-01"),
                idempotency_key=str(uuid4()),
            )
            versions = (
                await session.scalars(
                    select(GoalDefinitionRevisionModel).where(
                        GoalDefinitionRevisionModel.goal_id == UUID(first["id"])
                    )
                )
            ).all()
            assert len(versions) == 3 and len({v.recorded_at for v in versions}) == 1
            known = versions[0].recorded_at
    engine = build_domain_engine(provider)
    for view in ("definitions", "rules"):
        for day, expected in (
            ("2026-06-30", None),
            ("2026-08-01", first),
            ("2026-09-01", latest),
        ):
            bundle = await engine.execute(
                {
                    "queries": [
                        {
                            "name": "facts",
                            "domain": "goal",
                            "view": view,
                            "parameters": {
                                "as_of": day,
                                "known_at": known.isoformat(),
                                "goal_ids": [first["id"]],
                            },
                        }
                    ]
                }
            )
            rows = scalar_datasets(bundle)["facts"]["rows"]
            if expected is None:
                assert rows == []
            else:
                assert len(rows) == 1
                field = (
                    "definition.id"
                    if view == "definitions"
                    else "definition_revision_id"
                )
                assert rows[0][field] == expected["definition"]["id"]
                assert_proof(bundle, "facts")
