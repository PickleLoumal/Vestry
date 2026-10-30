"""Physical NUMERIC comparisons retain the supplied operand precision."""

import os

import pytest

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


def program():
    return {
        "queries": [
            {
                "name": "tx",
                "domain": "transaction",
                "parameters": {"as_of": "2026-10-03"},
            }
        ],
        "views": [{"name": "selected", "source": "tx"}],
    }


async def test_database_comparison_does_not_round_literal_to_money_scale(card_case):
    case = card_case
    await write(case, [payload(case, amount="1.23")])
    service = build_domain_engine(case["transactions"]._market_data_provider)
    request = program()
    request["views"][0]["where"] = [{"field": "amount", "op": "eq", "value": "1.23001"}]
    bundle = await service.execute(request)
    assert bundle["items"]["selected"]["row_count"] == 0
    request["views"][0]["where"] = [{"field": "amount", "op": "lt", "value": "1.23001"}]
    bundle = await service.execute(request)
    assert bundle["items"]["selected"]["row_count"] == 1


@pytest.mark.parametrize("selection", ["card", "cash", "missing"])
async def test_account_selection_returns_only_requested_scope_with_evidence(
    card_case, selection
):
    from uuid import uuid4

    from tests.support.vql_projection import runtime_datasets
    from tests.vql.test_native_sources_postgres import replay

    case = card_case
    account_id = case[selection] if selection != "missing" else str(uuid4())
    service = build_domain_engine(case["transactions"]._market_data_provider)
    bundle = await service.execute(
        {
            "queries": [{"name": "accounts", "domain": "account"}],
            "views": [
                {
                    "name": "selected",
                    "source": "accounts",
                    "where": [{"field": "id", "op": "eq", "value": account_id}],
                }
            ],
            "outputs": ["selected"],
        }
    )
    rows = runtime_datasets(bundle)["selected"]["rows"]
    captured = bundle["sources"][0]["data"]["accounts"]
    if selection == "missing":
        assert rows == captured == []
    else:
        assert [row["id"]["value"] for row in rows] == [account_id]
        assert [row["id"] for row in captured] == [account_id]
        assert rows[0]["type"]["value"] == (
            "credit_card" if selection == "card" else "asset"
        )
        replay(bundle)
