"""Funding identities survive native selection, aggregation and publication."""

from decimal import Decimal

import pytest
from sqlalchemy import Numeric, String, column, select, values

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_database import relational_session
from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql_goals import goal_funding_source_relation
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine


@pytest.mark.asyncio
async def test_equal_amounts_keep_goal_account_currency_and_source_identity(
    monkeypatch,
):
    async def ledger(_):
        return "ledger"

    def sources(*_args, **_kwargs):
        data = values(
            *(
                column(name, String)
                for name in (
                    "source_id",
                    "goal_id",
                    "goal_title",
                    "lifecycle_state",
                    "account_id",
                    "account_name",
                    "funding_account_id",
                    "currency",
                )
            ),
            column("contributed_amount", Numeric),
            column("outstanding_amount", Numeric),
            name="funding",
        ).data(
            [
                ("s1", "g1", "Travel", "paused", "a1", "Cash", "f1", "HKD", 1000, 1000),
                (
                    "s2",
                    "g2",
                    "Other",
                    "active",
                    "a2",
                    "Investment",
                    "f2",
                    "HKD",
                    1000,
                    1000,
                ),
                (
                    "s3",
                    "g3",
                    "Travel",
                    "paused",
                    "a3",
                    "Dollar",
                    "f3",
                    "USD",
                    1000,
                    1000,
                ),
            ]
        )
        return select(data)

    monkeypatch.setattr(LedgerGoalRepository, "resolved_ledger_id", ledger)
    monkeypatch.setattr(LedgerGoalRepository, "funding_source_relation", sources)
    relation = goal_funding_source_relation(CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER)
    engine = DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    program = {
        "queries": [{"name": "sources", "domain": "goal", "view": "funding_sources"}],
        "views": [
            {
                "name": "travel",
                "source": "sources",
                "where": [
                    {"field": "goal_id", "op": "eq", "value": "g1"},
                    {"field": "currency", "op": "eq", "value": "HKD"},
                ],
            }
        ],
        "outputs": ["travel"],
    }
    bundle = await engine.execute(program)
    (row,) = scalar_datasets(bundle)["travel"]["rows"]
    assert (row["source_id"], row["goal_id"], row["account_id"]) == ("s1", "g1", "a1")
    assert Decimal(row["outstanding_amount"]) == 1000
    assert row["currency"] == "HKD"
    assert len(bundle["sources"][0]["data"]["items"]) == 1
    snapshot, model = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["travel"]["ref"],),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=program,
        payload=bundle,
    )
    report = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert report.status == "passed", report.model_dump(mode="json")
    evidence = next(
        e for e in snapshot.evidence if e.locator.endswith(".outstanding_amount")
    )
    assert evidence.quantity.currency == "HKD"
    assert evidence.quantity.decimal_value == 1000
    assert "s1" in str(evidence.metadata)

    grouped = await engine.execute(
        {
            "queries": program["queries"],
            "views": [
                {
                    "name": "totals",
                    "source": "sources",
                    "group_by": ["currency"],
                    "aggregates": [
                        {"name": "amount", "op": "sum", "field": "outstanding_amount"}
                    ],
                }
            ],
            "outputs": ["totals"],
        }
    )
    assert {
        r["currency"]: Decimal(r["amount"])
        for r in scalar_datasets(grouped)["totals"]["rows"]
    } == {
        "HKD": Decimal(2000),
        "USD": Decimal(1000),
    }
