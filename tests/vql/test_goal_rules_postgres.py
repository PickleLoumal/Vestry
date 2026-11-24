"""Definition queries compose at the source and never evaluate goal health."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.support.vql_projection import runtime_datasets
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.application.services.vql import build_domain_engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.postgres_relations import PostgresRelations

card_case = _card_case


@pytest.mark.asyncio
async def test_current_goal_rules_preserve_revision_threshold_and_calendar_proof(
    card_case, monkeypatch
):
    provider = card_case["transactions"]._market_data_provider
    repo = LedgerGoalRepository(market_data_provider=provider)
    definition = {
        "title": "Monthly income target",
        "effective_from": (TODAY - timedelta(days=14)).isoformat(),
        "factors": [
            {
                "metric_key": "monthly_income",
                "window": {"kind": "trailing_months", "months": 3},
                "direction": "at_least",
                "healthy_boundary": "30000",
                "critical_boundary": "20000",
                "presentation_role": "primary",
                "health_effect": "required",
            }
        ],
    }
    goal = await repo.create(
        {"idempotency_key": str(uuid4()), "definition": definition}
    )
    old_revision = goal["definition"]["id"]
    definition["effective_from"] = TODAY.isoformat()
    definition["factors"][0]["healthy_boundary"] = "40000"
    goal = await repo.create_definition_revision(
        goal["id"], definition, idempotency_key=str(uuid4())
    )
    revision = goal["definition"]["id"]

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Rules must not expand an assessment or stage source rows")

    monkeypatch.setattr(GoalAssessmentService, "portfolio", forbidden)
    monkeypatch.setattr(LedgerGoalRepository, "list", forbidden)
    monkeypatch.setattr(PostgresRelations, "bind_values", forbidden)
    engine = build_domain_engine(provider)
    program = {
        "queries": [{"name": "rules", "domain": "goal", "view": "rules"}],
        "views": [
            {
                "name": "income_rules",
                "source": "rules",
                "where": [{"field": "healthy_boundary", "op": "gt", "value": "35000"}],
                "columns": [
                    "goal_id",
                    "goal_title",
                    "definition_revision_id",
                    "effective_from",
                    "metric_key",
                    "healthy_boundary",
                    "critical_boundary",
                    "window.months",
                ],
            }
        ],
    }
    bundle = await engine.execute(program)
    (row,) = runtime_datasets(bundle)["income_rules"]["rows"]
    assert row["definition_revision_id"]["value"] == revision != old_revision
    assert row["effective_from"]["value"] == TODAY.isoformat()
    assert Decimal(row["healthy_boundary"]["value"]) == 40000
    evidence, model = materialize(bundle)
    threshold = next(
        e for e in evidence.evidence if e.locator.endswith(".healthy_boundary")
    )
    assert threshold.quantity.semantic_role == "goal_threshold"
    assert threshold.quantity.per_unit == "month"
    assert threshold.quantity.temporal_scope == TODAY.isoformat()
    assert threshold.source_revision == revision
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["income_rules"]["ref"],), evidence=evidence
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id=card_case["owner"],
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=program,
        payload=bundle,
        ledger_id=str(card_case["ledger"]),
    )
    audit = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert audit.status == "passed", audit.model_dump_json(indent=2)
    program["queries"][0]["parameters"] = {"goal_ids": []}
    empty = await engine.execute(program)
    assert empty["items"]["income_rules"]["row_count"] == 0
