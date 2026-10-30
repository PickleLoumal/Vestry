"""Native selection has explicit field semantics, no product-name heuristics."""

from dataclasses import replace

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_projection import scalar_datasets
from vestry.application.services.vql import build_catalog
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,query,expected",
    [
        ("source_url", "netflix.COM", ["a"]),
        ("source_url", "netflx.com/acount", []),
        ("name", "网飞", ["a"]),
        ("name", "爱奇艺", ["b"]),
        ("name", "n", ["c"]),
        ("name", "ai", ["c"]),
        ("name", "app", ["d"]),
        ("name", "", ["a", "b", "c", "d"]),
    ],
)
async def test_unrestricted_contains_is_case_insensitive_and_preserves_unicode(
    field, query, expected
):
    calls = []

    async def read(parameters):
        calls.append(parameters.model_dump())
        return {
            "subscriptions": [
                {
                    "id": "a",
                    "name": "网飞会员",
                    "source_url": "https://www.NETFLIX.com/account",
                    "active": True,
                },
                {
                    "id": "b",
                    "name": "爱奇艺黄金会员",
                    "source_url": "https://www.iqiyi.com",
                    "active": True,
                },
                {
                    "id": "c",
                    "name": "OpenAI Plus",
                    "source_url": "https://chatgpt.com",
                    "active": True,
                },
                {
                    "id": "d",
                    "name": "WhatsApp",
                    "source_url": "https://whatsapp.com",
                    "active": False,
                },
            ],
            "query_scope": {"ledger_id": "L1", "as_of": "2026-10-15"},
        }

    relation = replace(build_catalog(None).resolve("subscription"), execute=read)
    bundle = await DomainQueryEngine(
        Catalog([relation]), session_scope=relational_session
    ).execute(
        {
            "queries": [
                {
                    "name": "contracts",
                    "domain": "subscription",
                    "parameters": {"as_of": "2026-10-15", "active_only": False},
                }
            ],
            "views": [
                {
                    "name": "matched",
                    "source": "contracts",
                    "columns": ["id", "name", "active"],
                    "where": [{"field": field, "op": "contains", "value": query}],
                }
            ],
        }
    )
    rows = scalar_datasets(bundle)["matched"]["rows"]
    assert [row["id"] for row in rows] == expected
    assert len(calls) == 1 and calls[0]["active_only"] is False
    if "d" in expected:
        assert rows[-1]["active"] is False
