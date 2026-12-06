"""Posted positions, installment exposure and statement debt remain distinct."""

import os
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.vql import build_domain_engine
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("opening", [Decimal("-1000"), Decimal("500")])
@pytest.mark.parametrize("as_of", [TODAY - timedelta(days=1), TODAY])
async def test_native_account_balance_keeps_its_basis_through_net_worth_and_evidence(
    card_case, opening, as_of
):
    case = card_case
    async with session_scope() as session:
        card = await session.get(AccountModel, UUID(case["card"]))
        card.opening_balance = opening
    provider = case["transactions"]._market_data_provider
    with command_request_scope(session_id="balance-basis", actor=case["owner"]):
        await build_command_executor(provider).execute(
            {
                "commands": [
                    {
                        "domain": "installment",
                        "action": "create",
                        "parameters": {
                            "name": "Balance basis installment",
                            "amount_basis": "principal_total",
                            "amount": "120",
                            "fee_basis": "none",
                            "currency": "HKD",
                            "frequency": "monthly",
                            "installments_total": 12,
                            "start_date": TODAY.isoformat(),
                            "adjustment_date": TODAY.isoformat(),
                            "account_id": case["card"],
                        },
                    }
                ]
            }
        )
    service = build_domain_engine(provider)
    result = await service.execute(
        {
            "queries": [
                {
                    "name": "accounts",
                    "domain": "account",
                    "parameters": {"as_of": as_of.isoformat()},
                },
                {
                    "name": "positions",
                    "domain": "financial",
                    "view": "positions",
                    "parameters": {"as_of": as_of.isoformat()},
                },
            ],
            "views": [
                {
                    "name": "card",
                    "source": "accounts",
                    "where": [{"field": "id", "op": "eq", "value": case["card"]}],
                    "columns": [
                        "id",
                        "account_type",
                        "posted_balance",
                        "current_balance",
                        "installment_outstanding_amount",
                        "is_liquid",
                    ],
                }
            ],
            "outputs": ["card", "positions"],
        }
    )
    data = scalar_datasets(result)
    (row,) = data["card"]["rows"]
    assert row["account_type"] == "credit_card"
    # Conversion posts on adjustment_date. The account credit and separate
    # installment liability net to zero.
    commitment = Decimal(120) if as_of >= TODAY else Decimal(0)
    posted = opening + commitment
    assert Decimal(str(row["posted_balance"])) == posted
    assert Decimal(str(row["installment_outstanding_amount"])) == commitment
    assert Decimal(str(row["current_balance"])) == opening
    position = next(p for p in data["positions"]["rows"] if p["name"] == "Stress card")
    assert Decimal(str(position["net_worth_contribution"])) == posted
    assert Decimal(str(position["asset_amount"])) == max(posted, 0)
    assert Decimal(str(position["liability_amount"])) == max(-posted, 0)
    assert not position["included_in_liquid_assets"]
    assert (
        sum(
            Decimal(str(p["net_worth_contribution"])) for p in data["positions"]["rows"]
        )
        == Decimal(5000) + opening
    )
    assert_proof(result, "card")
    assert_proof(result, "positions")


async def test_declared_account_columns_are_present_with_owned_nulls(
    card_case, monkeypatch
):
    import asyncio

    from tests.support.vql_publication import NativeRuntime
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.vql.sdk.ledger_client import query

    await card_case["repo"].create_confirmed_statement(
        account_id=card_case["card"],
        statement_balance=Decimal(1000),
        closing_date=TODAY - timedelta(days=1),
        due_date=TODAY + timedelta(days=5),
        minimum_payment_due=Decimal(75),
    )
    service = build_domain_engine(card_case["transactions"]._market_data_provider)
    runtime = NativeRuntime(service)
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        result = await asyncio.to_thread(
            query,
            {"queries": [{"name": "accounts", "domain": "account", "all_rows": True}]},
        )
    finally:
        await bridge.close()
    table = result["items"]["accounts"]
    snapshot = runtime.run.freeze()
    index = runtime.run.reference_index()
    assert len(table["rows"]) >= 2
    for row in table["rows"]:
        assert set(table["columns"]) == set(row)
        for field, cell in row.items():
            source = index.evidence_for_reference(cell.ref)
            assert source is not None, field
            if cell.value is None:
                assert source.literal.datatype == "null"
        if row["account_type"].value != "credit_card":
            assert row["installment_outstanding_amount"].value is None
            assert row["statement_payment_status"].value is None
        else:
            assert row["installment_outstanding_amount"].value == Decimal(0)
            assert row["statement_payment_status"].value == "payment_required"
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    answer = AnswerAttributor.compile_results(
        references=(table["ref"],), evidence=snapshot
    )
    verified = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert verified.status == "passed", verified.model_dump_json()
