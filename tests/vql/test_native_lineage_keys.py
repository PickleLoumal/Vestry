from decimal import Decimal

import pytest
from sqlalchemy import JSON, Integer, Numeric, column, select, values

from tests.support.vql_database import relational_session
from vestry.vql.contracts import Aggregate, Predicate, View
from vestry.vql.native_plan import NativePlan, NativeSource


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [2, 2000])
async def test_shared_ancestors_retain_complete_json_records_and_edge_occurrences(
    count,
):
    payload = {"nested": ["unchanged", None, {"amount": "1.00"}]}
    relation = values(
        column("id", Integer),
        column("amount", Numeric),
        column("payload", JSON),
        name="entries",
    ).data([(i, Decimal(i), payload) for i in range(1, count + 1)])
    plan = NativePlan()
    plan.source(
        "entries", NativeSource(select(relation), ("id",), lambda rows: {"items": rows})
    )
    plan.view(
        View(
            name="all",
            source="entries",
            aggregates=[Aggregate(name="total", op="sum", field="amount")],
        )
    )
    plan.view(
        View(
            name="last",
            source="entries",
            where=[Predicate(field="id", op="eq", value=count)],
            aggregates=[Aggregate(name="total", op="sum", field="amount")],
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["all", "last"])
    assert result["rows_all"][0]["a0"] == Decimal(count * (count + 1) // 2)
    assert result["rows_last"][0]["a0"] == Decimal(count)
    assert len(result["rows_entries"]) == count
    assert {row["id"] for row in result["rows_entries"]} == set(range(1, count + 1))
    assert all(row["payload"] == payload for row in result["rows_entries"])
    assert len(result["edges_all_entries"]) == count
    assert len(result["edges_last_entries"]) == 1
