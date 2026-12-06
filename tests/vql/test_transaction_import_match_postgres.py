"""A single native batch reconciles notices with posted payment evidence."""

import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import PROVIDER, TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services import transaction_classification
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.vql import build_domain_engine
from vestry.application.services.vql_commands import build_command_executor

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_match_relation_uses_scoped_source_identity_and_all_financial_candidates(
    card_case, monkeypatch
):
    row = {
        "type": "expense",
        "description": "Lunch",
        "source_account_id": card_case["card"],
        "date": TODAY.isoformat(),
        "currency": "HKD",
        "amount": "72.00",
        "category_id": card_case["expense_category"],
        "tags": ["Daily Expenses"],
        "sources": [{"provider": "gmail", "external_id": "lunch"}],
    }
    breakfast = {
        **row,
        "description": "Breakfast",
        "sources": [{"provider": "gmail", "external_id": "breakfast"}],
    }
    transfer = {
        **row,
        "type": "transfer",
        "category_id": None,
        "tags": [],
        "destination_account_id": card_case["cash"],
        "sources": [],
    }
    foreign = {
        **row,
        "original_amount": "20",
        "original_currency": "USD",
        "settled_amount": "156",
        "amount": "156",
        "sources": [],
    }
    rows = [row, breakfast, transfer, foreign]
    await build_command_executor(PROVIDER).execute(
        {"commands": [{"domain": "transaction", "action": "insert", "parameters": {"rows": rows}}]}
    )

    inputs = [
        row,
        {**row, "sources": []},
        {**row, "sources": [{"provider": "gmail", "external_id": "other"}]},
        {**row, "sources": [], "type": "income"},
        {**row, "sources": [], "source_account_id": card_case["cash"]},
        {**row, "date": "2090-12-02"},
        transfer,
        {**transfer, "destination_account_id": card_case["card"]},
        {**row, "amount": "20", "currency": "USD", "sources": []},
        {**foreign, "original_currency": "EUR"},
        {**row, "sources": [*row["sources"], *breakfast["sources"]]},
    ]
    resolve = Mock(
        return_value=SimpleNamespace(enabled=False, model="test", provider="typesafe")
    )
    monkeypatch.setattr(transaction_classification, "resolve_binding", resolve)
    query = {
        "name": "matches",
        "domain": "transaction",
        "view": "classification_matches",
        "parameters": {"rows": inputs},
    }
    with command_request_scope(
        session_id="reconcile-notices", actor=card_case["owner"]
    ):
        engine = build_domain_engine(PROVIDER)
        bundle = await engine.execute({"queries": [query]})
        resolve.assert_not_called()
        full = await engine.execute(
            {"queries": [query, {**query, "name": "summary", "view": "classification"}]}
        )
    assert full["reads"] == {"executed": 1, "reused": 1}
    assert (
        scalar_datasets(full)["matches"]["rows"]
        == scalar_datasets(bundle)["matches"]["rows"]
    )
    matches = scalar_datasets(bundle)["matches"]["rows"]
    assert [m["kind"] for m in matches] == [
        "imported",
        "possible_duplicate",
        "unmatched",
        "unmatched",
        "unmatched",
        "repeated_source",
        "possible_duplicate",
        "unmatched",
        "possible_duplicate",
        "unmatched",
        "source_conflict",
    ]
    assert (
        len(matches[0]["transaction_ids"]) == 1
        and len(matches[1]["transaction_ids"]) == 2
    )
    assert matches[5]["transaction_ids"] == matches[0]["transaction_ids"]
