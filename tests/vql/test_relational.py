"""Relational semantics on the sole native PostgreSQL expression graph."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.contracts import Join, View
from vestry.vql.native_plan import NativePlan


def source(rows):
    fields = {field for row in rows for field in row} | {"amount", "group"}
    columns, records, observations = {}, [], {}
    for field in fields:
        example = next((row[field] for row in rows if row.get(field) is not None), None)
        columns[field] = {
            "type": "quantity"
            if isinstance(example, Decimal) or field == "amount"
            else "string",
            **(
                {"format": "date-time"}
                if isinstance(example, datetime)
                else {"format": "date"}
                if isinstance(example, date)
                else {}
            ),
        }
    for index, row in enumerate(rows):
        cells = {}
        for field, value in row.items():
            if value is None:
                continue
            locator = f"rows.{index}.{field}"
            cells[field] = locator
            quantity = (
                {"numeric_value": value, "unit": "currency", "currency": "HKD"}
                if isinstance(value, Decimal)
                else {
                    "literal": CanonicalLiteral(
                        lexical_value=value.isoformat()
                        if isinstance(value, date)
                        else str(value),
                        datatype="datetime"
                        if isinstance(value, datetime)
                        else "date"
                        if isinstance(value, date)
                        else "string",
                        semantic_key=LiteralSemanticKey(
                            field_id=field, entity_id=str(index)
                        ),
                    )
                }
            )
            observations[locator] = EvidenceObservation(
                source="ledger",
                kind="observation",
                label=field,
                locator=locator,
                display_value=value.isoformat()
                if isinstance(value, date)
                else str(value),
                **quantity,
            )
        records.append({"key": str(index), "cells": cells})
    return {"rows": records, "columns": columns, "scope": {}}, observations


async def select_rows(rows, **options):
    item, observations = source(rows)
    plan = NativePlan()
    plan.captured_result("input", item, observations)
    plan.view(View(name="selected", source="input", **options))
    async with relational_session() as session:
        result = await plan.execute(session, ["selected"])
    return [int(row["__row"]) for row in result["rows_selected"]]


@pytest.mark.parametrize("descending,expected", [(False, [1, 0, 2]), (True, [0, 1, 2])])
async def test_sort_preserves_original_identity_and_nulls_last(descending, expected):
    assert (
        await select_rows(
            [{"amount": Decimal("3.2")}, {"amount": Decimal("1.1")}, {"amount": None}],
            order_by=[{"field": "amount", "descending": descending}],
        )
        == expected
    )


@pytest.mark.parametrize("limit,expected", [(0, []), (1, [1]), (None, [1, 0, 2])])
async def test_explicit_limit_selects_ordered_original_coordinates(limit, expected):
    assert (
        await select_rows(
            [{"amount": Decimal("3.2")}, {"amount": Decimal("1.1")}, {"amount": None}],
            order_by=[{"field": "amount"}],
            limit=limit,
        )
        == expected
    )


@pytest.mark.parametrize(
    "op,value,expected",
    [
        ("is_null", None, [2]),
        ("ne", None, [0, 1]),
        ("in", ["1.1"], [1]),
        ("gte", "3.2", [0]),
        ("eq", None, [2]),
    ],
)
async def test_predicates_have_sql_null_semantics(op, value, expected):
    assert (
        await select_rows(
            [{"amount": Decimal("3.2")}, {"amount": Decimal("1.1")}, {"amount": None}],
            where=[{"field": "amount", "op": op, "value": value}],
        )
        == expected
    )


async def test_contains_uses_native_string_types_without_coercing_financial_values():
    rows = [
        {"group": "USD card", "amount": Decimal("1.2")},
        {"group": "HKD card", "amount": None},
    ]
    assert await select_rows(
        rows, where=[{"field": "group", "op": "contains", "value": "usd"}]
    ) == [0]
    with pytest.raises(ValueError, match=r"contains requires text operands.*amount"):
        await select_rows(
            rows, where=[{"field": "amount", "op": "contains", "value": "USD"}]
        )


@pytest.mark.parametrize("search", ["äbc", "ÄBC", "CAFÉ", "café"])
async def test_contains_preserves_unicode_case_matching(search):
    assert await select_rows(
        [{"group": "ÄBC café"}],
        where=[{"field": "group", "op": "contains", "value": search}],
    ) == [0]


@pytest.mark.parametrize("negate,expected", [(False, [1]), (True, [0, 2])])
async def test_unary_null_predicate_has_no_implicit_boolean_argument(negate, expected):
    assert (
        await select_rows(
            [{"amount": Decimal(0)}, {"amount": None}, {"amount": Decimal(1)}],
            where=[{"field": "amount", "op": "is_null", "negate": negate}],
        )
        == expected
    )
    from vestry.vql.contracts import Predicate

    with pytest.raises(ValueError, match="unary"):
        Predicate(field="amount", op="is_null", value=False)


@pytest.mark.parametrize("empty", [False, True])
async def test_decimal_reduction_members_and_empty_semantics(empty):
    rows = (
        []
        if empty
        else [
            {"amount": Decimal("0.1")},
            {"amount": Decimal("0.2")},
            {"amount": Decimal("0.2")},
            {"amount": None},
        ]
    )
    item, observations = source(rows)
    plan = NativePlan()
    plan.captured_result("input", item, observations)
    plan.view(
        View(
            name="total",
            source="input",
            aggregates=[
                {"name": op, "op": op, "field": "amount"}
                for op in ("sum", "mean", "min", "max", "count")
            ],
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["total"])
    actual = result["rows_total"][0]
    assert [actual[f"a{i}"] for i in range(5)] == (
        [None, None, None, None, 0]
        if empty
        else [
            Decimal("0.5"),
            Decimal("0.16666666666666666666666666666666666667"),
            Decimal("0.1"),
            Decimal("0.2"),
            3,
        ]
    )
    assert len(result["edges_total_input"]) == len(rows)


async def test_datetime_comparison_uses_instants_not_lexical_timezone_text():
    rows = [
        {"instant": datetime.fromisoformat(value)}
        for value in (
            "2026-10-15T02:00:00+08:00",
            "2026-10-14T23:00:00+00:00",
            "2026-10-15T00:00:00+00:00",
        )
    ]
    assert await select_rows(
        rows,
        where=[{"field": "instant", "op": "lt", "value": "2026-10-15T00:00:00Z"}],
        order_by=[{"field": "instant"}],
    ) == [0, 1]


async def test_date_filter_uses_declared_date_type():
    assert await select_rows(
        [{"date": date(2026, 9, 30)}, {"date": date(2026, 10, 15)}],
        where=[{"field": "date", "op": "gte", "value": "2026-10-01"}],
    ) == [1]


async def test_negation_preserves_sql_null_semantics():
    assert await select_rows(
        [{"group": "Subscription: A"}, {"group": "A"}, {"group": None}],
        where=[
            {
                "field": "group",
                "op": "contains",
                "value": "Subscription:",
                "negate": True,
            }
        ],
    ) == [1]


@pytest.mark.parametrize("how,expected", [("semi", [0, 2]), ("anti", [1])])
async def test_set_join_never_treats_null_as_a_matching_identity(how, expected):
    item, observations = source([{"group": "a"}, {"group": None}, {"group": "b"}])
    plan = NativePlan()
    for name in ("a", "b"):
        plan.captured_result(name, item, observations)
    plan.join(
        Join(
            name="selected",
            left="a",
            right="b",
            on={"group": "group"},
            how=how,
            cardinality="one_to_one",
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["selected"])
    assert sorted(int(row["__left"]) for row in result["rows_selected"]) == expected
