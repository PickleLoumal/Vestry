"""History suggestions must survive VQL's evidence-backed numeric projection."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_projection import scalar_datasets
from vestry.application.services.vql import build_catalog
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine


@pytest.mark.asyncio
async def test_candidate_counts_and_scores_survive_shared_defaults_projection():
    accounts = [{"id": "card", "name": "Card", "count": 8, "score": 0.9}]
    categories = [
        {"id": "dining", "name": "餐饮", "path": "餐饮", "count": 9, "score": 0.9},
        {"id": "social", "name": "社交", "path": "社交", "count": 2, "score": 0.4},
    ]
    source = {
        "ledger_id": "ledger",
        "as_of": "2026-11-05",
        "matched_transaction_ids": [str(i) for i in range(11)],
        "match_count": 11,
        "top_accounts": accounts,
        "top_categories": categories,
        "overall_score": 0.9,
        "suggested_tags": ["Daily Expenses", "Unexpected Expenses"],
        "tag_confidence": "high",
    }
    reads = []

    async def read(parameters):
        reads.append(parameters)
        return source

    views = ["defaults", "candidate_accounts", "candidate_categories", "suggested_tags"]
    catalog = build_catalog(None)
    (extract,) = catalog.resolve("transaction", "defaults").extractors
    locators = [observation.locator for observation in extract(source)]
    assert locators.count("top_categories.0.score") == 1
    assert locators.count("top_accounts.0.score") == 1
    assert not any(
        path.startswith(("top_category.", "top_account.")) for path in locators
    )
    engine = DomainQueryEngine(
        Catalog(
            [replace(catalog.resolve("transaction", v), execute=read) for v in views]
        ),
        session_scope=relational_session,
    )
    bundle = await engine.execute(
        {
            "queries": [
                {
                    "name": v,
                    "domain": "transaction",
                    "view": v,
                    "parameters": {
                        "query": "晚餐",
                        "amount": "100",
                        "as_of": "2026-11-05",
                    },
                }
                for v in views
            ],
            "outputs": views,
        }
    )
    data = scalar_datasets(bundle)
    assert len(reads) == 1
    candidate = data["candidate_categories"]["rows"][0]
    assert candidate["category_id"] == "dining"
    assert "id" not in candidate
    assert catalog.resolve("transaction", "candidate_categories").grain == [
        "category_id"
    ]
    assert [Decimal(row["count"]) for row in data["candidate_categories"]["rows"]] == [
        9,
        2,
    ]
    assert [Decimal(row["score"]) for row in data["candidate_categories"]["rows"]] == [
        Decimal("0.9"),
        Decimal("0.4"),
    ]
    assert Decimal(data["candidate_accounts"]["rows"][0]["count"]) == 8
    assert Decimal(data["candidate_accounts"]["rows"][0]["score"]) == Decimal("0.9")
    defaults = data["defaults"]["rows"][0]
    assert "top_category.score" not in defaults
    assert "overall_score" not in defaults
    assert defaults["tag_confidence"] == "high"
    assert [row["tag"] for row in data["suggested_tags"]["rows"]] == [
        "Daily Expenses",
        "Unexpected Expenses",
    ]

    assert defaults["category_id"] == candidate["category_id"]
    assert defaults["category_path"] == candidate["path"]
    assert defaults["budget_tag"] == "Daily Expenses"
    projected = bundle["items"]["defaults"]["rows"][0]["cells"]
    assert projected["category_id"].endswith("top_categories.0.id")
    assert projected["budget_tag"].endswith("suggested_tags.0")

    source.update(
        top_categories=[], suggested_tags=[], match_count=0, matched_transaction_ids=[]
    )
    empty = await engine.execute(
        {
            "queries": [
                {
                    "name": "entry",
                    "domain": "transaction",
                    "view": "defaults",
                    "parameters": {"query": "new purchase", "as_of": "2026-11-05"},
                }
            ],
        }
    )
    cells = empty["items"]["entry"]["rows"][0]["cells"]
    assert "category_id" not in cells and "budget_tag" not in cells


def test_defaults_require_a_description_or_typed_amount():
    from jsonschema import Draft202012Validator

    contract = build_catalog(None).resolve("transaction", "defaults").parameters
    schema = Draft202012Validator(contract.model_json_schema())
    as_of = {"as_of": "2026-12-02"}
    dollar = contract.model_validate({**as_of, "amount": "49", "currency": "usd"})
    assert (dollar.query, dollar.amount, dollar.currency) == ("", Decimal("49"), "USD")
    assert contract.model_validate({**as_of, "query": "711"}).query == "711"
    for valid in ({"query": "711"}, {"amount": "49", "currency": "USD"},
                  {"query": "711", "amount": "49", "currency": "USD"}):
        assert schema.is_valid(as_of | valid)
        contract.model_validate(as_of | valid)
    for incomplete in (
        {},
        {"query": " "},
        {"amount": "49"},
        {"currency": "USD"},
        {"tags": ["Daily Expenses"]},
    ):
        assert not schema.is_valid(as_of | incomplete)
        with pytest.raises(ValueError):
            contract.model_validate(as_of | incomplete)
    with pytest.raises(ValueError):
        contract.model_validate(as_of | {"amount": "49", "currency": "ZZZ"})
