"""Confirmed assumptions have a source query independent of historical flows."""

from decimal import Decimal

import pytest
from sqlalchemy import text

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql import build_domain_engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.ledger.db import session_scope
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.postgres_relations import PostgresRelations

card_case = _card_case


@pytest.mark.asyncio
async def test_confirmed_estimate_reads_its_source_and_keeps_full_proof(
    card_case, monkeypatch
):
    def forbidden(*_args, **_kwargs):
        raise AssertionError(
            "Estimate query expanded posted cash flow or staged values"
        )

    monkeypatch.setattr(LedgerAnalyticsRepository, "get_monthly_cashflow", forbidden)
    monkeypatch.setattr(PostgresRelations, "bind_values", forbidden)
    owner = card_case["owner"]
    async with session_scope() as db:
        await db.execute(
            text("""
            INSERT INTO user_financial_baselines
              (owner_user_id, reporting_currency, average_monthly_take_home_income,
               average_monthly_all_in_expenses, income_stability,
               expense_tag_percentages, confirmed_at, onboarding_idempotency_key)
            VALUES (:owner, 'HKD', 42000.50, 28000.25, 'somewhat_variable', '{}',
                    '2026-10-04T09:00:00Z', :owner)
        """),
            {"owner": owner},
        )
    try:
        engine = build_domain_engine(card_case["transactions"]._market_data_provider)
        program = {
            "queries": [
                {
                    "name": "estimate",
                    "domain": "financial",
                    "view": "estimate",
                    "parameters": {"as_of": "2026-10-04"},
                }
            ]
        }
        bundle = await engine.execute(program)
        evidence, model = materialize(bundle)
        estimates = [e for e in evidence.evidence if "(onboarding)" in e.label]
        assert {e.quantity.decimal_value for e in estimates} == {
            Decimal("42000.50"),
            Decimal("28000.25"),
            Decimal("14000.25"),
        }
        assert all(e.metadata["basis"] == "user_estimate" for e in estimates)
        answer = AnswerAttributor.compile_results(
            references=(model["items"]["estimate"]["ref"],), evidence=evidence
        )
        source = ToolResultSnapshot.capture(
            interaction_id="vql-test",
            user_id=owner,
            session_id="vql-session",
            run_id="vql-test",
            call_id="query",
            tool_name="vql",
            arguments=program,
            payload=bundle,
        )
        proof = verify_answer_snapshot(
            answer, interaction_id="vql-test", source_snapshots=(source,)
        )
        assert proof.status == "passed", __import__("json").dumps(
            proof.model_dump(mode="json"), indent=2
        )
        assert bundle["items"]["estimate"]["row_count"] == 1
        program["queries"][0]["parameters"]["as_of"] = "2026-10-03"
        earlier = await engine.execute(program)
        assert earlier["items"]["estimate"]["row_count"] == 0
    finally:
        async with session_scope() as db:
            await db.execute(
                text(
                    "DELETE FROM user_financial_baselines WHERE owner_user_id = :owner"
                ),
                {"owner": owner},
            )
