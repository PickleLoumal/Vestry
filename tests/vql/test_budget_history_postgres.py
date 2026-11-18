"""Category/month source grain, SQL reductions and native numeric provenance."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import Boolean, Date, Numeric, String, column, select, values

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime, returned_item
from vestry.application.services import budget_history
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.ledger.services.reported_flow import category_month_statement
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.native_plan import NativeSource


def flow_rows(*, missing=False):
    table = values(
        column("root_category_id", String),
        column("root_category_name", String),
        column("transaction_date", Date),
        column("amount_base", Numeric),
        column("missing_category_history", Boolean),
        name="recorded_expenses",
    ).data(
        [
            ("a", "Historical A", date(2026, 5, 2), Decimal("1.01"), missing),
            ("a", "Historical A", date(2026, 5, 3), Decimal("2.02"), False),
            ("a", "Historical A", date(2026, 7, 3), Decimal("4.04"), False),
            ("b", "Same name", date(2026, 5, 3), Decimal("3.03"), False),
            ("retired", "Archived", date(2026, 6, 3), Decimal("5.05"), False),
            (None, "Uncategorized", date(2026, 7, 3), Decimal("6.06"), False),
        ]
    )
    return select(table)


def category_rows():
    table = values(
        column("category_id", String), column("category", String), name="registry"
    ).data([("a", "Same name"), ("b", "Same name"), ("empty", "No activity")])
    return select(table)


def statement(*, missing=False):
    return category_month_statement(
        flow_rows(missing=missing),
        category_rows(),
        start=date(2026, 5, 1),
        end=date(2026, 7, 31),
        currency="HKD",
    )


@pytest.mark.asyncio
async def test_month_grid_preserves_category_identity_zeros_and_decimal_totals():
    async with relational_session() as session:
        records = (await session.execute(statement())).mappings().all()
    cells = {(r["category_key"], r["month"]): r for r in records}
    assert len(records) == 15
    assert cells["a", "2026-05"]["amount"] == Decimal("3.03")
    assert cells["a", "2026-05"]["source_posting_count"] == 2
    assert cells["b", "2026-05"]["amount"] == Decimal("3.03")
    assert cells["a", "2026-06"]["amount"] == Decimal(0)
    assert cells["empty", "2026-07"]["source_posting_count"] == 0
    assert cells["retired", "2026-06"]["category"] == "Archived"
    assert cells["a", "2026-05"]["category"] == "Same name"
    assert cells["name:Uncategorized", "2026-07"]["amount"] == Decimal("6.06")
    assert all(isinstance(r["amount"], Decimal) for r in records)
    assert sum(r["amount"] for r in records) == Decimal("21.21")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "as_of,months,start,end",
    [
        ("2026-08-20", 3, date(2026, 5, 1), date(2026, 7, 31)),
        ("2024-03-01", 1, date(2024, 2, 1), date(2024, 2, 29)),
    ],
)
async def test_history_owns_ledger_complete_month_bounds_and_missing_history(
    monkeypatch, as_of, months, start, end
):
    ledger = UUID("49af0644-7b51-4e25-bb28-755d6d9c93c6")
    repo = AsyncMock()
    repo.resolved_ledger_id.return_value = ledger
    repo.get_reporting_currency.return_value = "HKD"
    repo.reporting_flow_relation.return_value = flow_rows()
    monkeypatch.setattr(budget_history, "LedgerAnalyticsRepository", lambda **_: repo)
    relation = build_catalog(None).resolve("budget", "history")
    source = await relation.execute(relation.parameters(as_of=as_of, months=months))
    repo.reporting_flow_relation.assert_awaited_once_with(
        ledger_id=ledger,
        base_currency="HKD",
        start_bound=start,
        end_bound=end,
        tx_type="expense",
        respect_budget_exclusion=True,
    )
    assert source.scope["ledger_id"] == str(ledger)
    assert source.constants == {"currency": "HKD"}
    assert source.keys == ("category_key", "month")
    assert "monthly_amounts" not in relation.columns
    with pytest.raises(ValueError, match="Posted category history is missing"):
        source.capture([{"missing_category_history": True}])
    assert source.capture([]) == {"items": [], "query_scope": source.scope}


@pytest.mark.asyncio
async def test_native_history_filter_group_and_proof_keep_month_currency_and_identity():
    relation = build_catalog(None).resolve("budget", "history")
    scope = {
        "ledger_id": "synthetic",
        "start_date": "2026-05-01",
        "end_date": "2026-07-31",
        "as_of": "2026-08-20",
        "reporting_currency": "HKD",
    }

    async def load(_):
        return NativeSource(
            statement(),
            ("category_key", "month"),
            lambda rows: {"items": rows, "query_scope": scope},
            scope=scope,
        )

    runtime = NativeRuntime(
        DomainQueryEngine(
            Catalog([replace(relation, execute=load)]), session_scope=relational_session
        )
    )
    published = await runtime.query(
        {
            "queries": [
                {
                    "name": "history",
                    "domain": "budget",
                    "view": "history",
                    "parameters": {"as_of": "2026-08-20", "months": 3},
                }
            ],
            "views": [
                {
                    "name": "may",
                    "source": "history",
                    "where": [{"field": "month", "op": "eq", "value": "2026-05"}],
                    "columns": [
                        "category_id",
                        "month",
                        "amount",
                        "currency",
                        "source_posting_count",
                    ],
                },
                {
                    "name": "by_month",
                    "source": "history",
                    "group_by": ["month"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                },
            ],
            "outputs": ["may", "by_month"],
        }
    )
    may = returned_item(published, "may")
    refs = ModelEvidenceReferenceIndex.from_snapshot(runtime.run.freeze())
    selected = {row["category_id"]["value"]: row for row in may["rows"]}
    left, right = selected["a"]["amount"], selected["b"]["amount"]
    assert Decimal(str(left["value"])) == Decimal("3.03")
    assert left["ref"] != right["ref"]
    for category in ("a", "b"):
        fact = refs.evidence_for_reference(selected[category]["amount"]["ref"])
        assert fact.quantity.currency == "HKD"
        assert fact.quantity.temporal_scope == "2026-05"
        assert fact.quantity.entity_scope == f"category:{category}"
    totals = returned_item(published, "by_month")
    assert {
        r["month"]["value"]: Decimal(str(r["total"]["value"])) for r in totals["rows"]
    } == {
        "2026-05": Decimal("6.06"),
        "2026-06": Decimal("5.05"),
        "2026-07": Decimal("10.10"),
    }
    answer = AnswerAttributor.compile_results(
        references=(may["ref"], totals["ref"]), evidence=runtime.run.freeze()
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        ).status
        == "passed"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("currency", ["HKD", "USD"])
async def test_reporting_currency_survives_group_mean_and_period_reduction(
    monkeypatch, currency
):
    repo = AsyncMock()
    repo.resolved_ledger_id.return_value = UUID("49af0644-7b51-4e25-bb28-755d6d9c93c6")
    repo.get_reporting_currency.return_value = currency
    repo.reporting_flow_relation.return_value = flow_rows()
    monkeypatch.setattr(budget_history, "LedgerAnalyticsRepository", lambda **_: repo)
    relation = build_catalog(None).resolve("budget", "history")
    native = await relation.execute(relation.parameters(as_of="2026-08-20", months=3))
    native = replace(
        native,
        statement=category_month_statement(
            flow_rows(),
            category_rows(),
            start=date(2026, 5, 1),
            end=date(2026, 7, 31),
            currency=currency,
        ),
    )

    async def load(_):
        return native

    runtime = NativeRuntime(
        DomainQueryEngine(
            Catalog([replace(relation, execute=load)]), session_scope=relational_session
        )
    )
    result = await runtime.query(
        {
            "queries": [{"name": "history", "domain": "budget", "view": "history"}],
            "views": [
                {
                    "name": "monthly",
                    "source": "history",
                    "group_by": ["month"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                }
            ],
            "inputs": [
                {
                    "kind": "assumption",
                    "name": "reserve",
                    "value": "70.7",
                    "unit": currency,
                    "label": "Reserve",
                    "scenario_id": "coverage",
                }
            ],
            "metrics": [
                {"name": "average", "expression": "mean(monthly.total)"},
                {"name": "ratio", "expression": "reserve / average"},
                {
                    "name": "monthly_rate",
                    "expression": "average / quantity(1, 'month')",
                },
                {"name": "months", "expression": "reserve / monthly_rate"},
                {
                    "name": "months_inline",
                    "expression": "(reserve / average) * quantity(1, 'month')",
                },
            ],
            "outputs": ["ratio", "months", "months_inline"],
        }
    )
    for name, unit in (
        ("ratio", "ratio"),
        ("months", "month"),
        ("months_inline", "month"),
    ):
        item = returned_item(result, name)
        assert Decimal(str(item["rows"][0]["value"]["value"])) == Decimal(10)
        assert item["columns"]["value"]["unit"] == unit
    answer = AnswerAttributor.compile_results(
        references=tuple(
            returned_item(result, name)["ref"]
            for name in ("ratio", "months", "months_inline")
        ),
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked
