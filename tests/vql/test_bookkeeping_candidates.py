"""History suggestions must survive VQL's evidence-backed numeric projection."""

import sys
from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch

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
        "suggested_tags": ["Daily Expenses", "Friends"],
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
    assert Decimal(defaults["overall_score"]) == Decimal("0.9")
    assert defaults["tag_confidence"] == "high"
    assert [row["tag"] for row in data["suggested_tags"]["rows"]] == [
        "Daily Expenses",
        "Friends",
    ]

    # Exercise the workflow's executable example against these same real views.
    from vestry.prompts.registry import get_prompt
    from vestry.vql.sdk import ledger_client

    example = get_prompt("strategist/bookkeeping-v1").split("```python\n")[1]
    example = example.split("```", 1)[0]
    with (
        patch.dict(sys.modules, ledger_client=ledger_client),
        patch.object(ledger_client, "query") as query,
    ):
        exec(
            example,
            {
                "description": "晚餐",
                "transaction_type": "expense",
                "needs_budget_tag": True,
                "needs_category": True,
            },
        )
    program = query.call_args.args[0]
    # The host binds this observation date in a live turn.
    for source_query in program["queries"]:
        source_query["parameters"]["as_of"] = "2026-11-05"
    reads.clear()
    example_data = scalar_datasets(await engine.execute(program))
    assert len(reads) == 1
    assert example_data["categories"]["rows"][0]["category_id"] == "dining"
    assert [row["tag"] for row in example_data["suggested_tags"]["rows"]] == [
        "Daily Expenses",
        "Friends",
    ]

    for kind, category, tag, expected in [
        ("income", True, True, ["candidate_categories"]),
        ("income", False, True, []),
        ("expense", False, True, ["suggested_tags"]),
        ("expense", True, False, ["candidate_categories"]),
        ("expense", False, False, []),
        ("transfer", True, True, []),
    ]:
        with (
            patch.dict(sys.modules, ledger_client=ledger_client),
            patch.object(ledger_client, "query") as query,
        ):
            exec(
                example,
                {
                    "description": "现金",
                    "transaction_type": kind,
                    "needs_category": category,
                    "needs_budget_tag": tag,
                },
            )
        if expected:
            query.assert_called_once()
            plan = query.call_args.args[0]
            assert [q["view"] for q in plan["queries"]] == expected
            for binding in plan["queries"]:
                binding["parameters"]["as_of"] = "2026-11-05"
            assert set(scalar_datasets(await engine.execute(plan))) == {
                q["name"] for q in plan["queries"]
            }
        else:
            query.assert_not_called()
