"""Currency expressions use the existing relational conversion and source graph."""

from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import materialize
from tests.vql.test_native_sources_postgres import replay
from tests.vql.test_quantity_derivations import quantities_engine
from vestry.vql.metric_expression import Operand, bind_expression


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "expression",
    [
        "sum(convert_currency(rows.amount, 'HKD', fx))",
        "convert_currency(sum(rows.amount), 'HKD', fx)",
        "sum(convert_currency(rows.amount * 2, 'HKD', fx)) / 2",
        "convert_currency(sum(rows.amount) * 2, 'HKD', fx) / 2",
        "sum(period_equivalent(convert_currency(rows.amount, 'HKD', fx), 'year')) / 12",
        "sum(convert_currency(period_equivalent(rows.amount, 'year'), 'HKD', fx)) / 12",
    ],
)
async def test_currency_composition_preserves_all_source_rows_and_fx(expression):
    service, calls = quantities_engine()
    result = await service.execute(
        {
            "queries": [
                {"name": "rows", "domain": "transaction"},
                {"name": "fx", "domain": "financial", "view": "fx"},
            ],
            "metrics": [{"name": "converted", "expression": expression}],
        }
    )
    assert Decimal(scalar_datasets(result)["converted"]["rows"][0]["value"]) == (
        Decimal("246.49") * Decimal("7.846")
    )
    assert len(calls) == 1
    assert set(result["items"]) == {"converted"}
    replay(result)
    snapshot, _ = materialize(result)
    output_locator = result["items"]["converted"]["rows"][0]["cells"]["value"]
    output = next(e for e in snapshot.evidence if e.locator == output_locator)
    assert output.quantity.currency == "HKD"
    # All five amounts plus the dated rate remain in the captured source graph.
    assert len([e for e in snapshot.evidence if e.locator.endswith(".amount")]) == 5
    assert any(
        e.quantity and e.quantity.decimal_value == Decimal("7.846")
        for e in snapshot.evidence
    )


@pytest.mark.asyncio
async def test_row_expression_discovers_rate_dependency_before_ordering():
    service, _ = quantities_engine()
    result = await service.execute(
        {
            "queries": [
                {"name": "rows", "domain": "transaction"},
                {"name": "rates", "domain": "financial", "view": "fx"},
            ],
            "views": [
                {
                    "name": "converted",
                    "source": "rows",
                    "columns": ["value"],
                    "derive": [
                        {
                            "name": "value",
                            "op": "expression",
                            "expression": (
                                "period_equivalent(convert_currency(amount, "
                                "'HKD', rates), 'year')"
                            ),
                        }
                    ],
                }
            ],
        }
    )
    assert [
        Decimal(r["value"]) for r in scalar_datasets(result)["converted"]["rows"]
    ] == [
        Decimal(v) * Decimal("7.846") * 12
        for v in ("20", "20", "13.49", "186.50", "6.50")
    ]
    assert set(result["items"]["converted"]["columns"]) == {"value"}
    replay(result)


def test_rate_relation_is_not_a_quantity_operand_or_captured_python_keyword():
    bound = bind_expression("sum(convert_currency(class.raise, 'HKD', from))")
    assert bound.references == (Operand("class", "raise"),)
    assert bound.rate_relations == ("from",)


@pytest.mark.asyncio
async def test_missing_rate_relation_is_a_declared_dependency_error():
    service, _ = quantities_engine()
    with pytest.raises(ValueError, match=r"Unknown relation.*missing"):
        await service.execute(
            {
                "queries": [{"name": "rows", "domain": "transaction"}],
                "metrics": [
                    {
                        "name": "converted",
                        "expression": (
                            "sum(convert_currency(rows.amount, 'HKD', missing))"
                        ),
                    }
                ],
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("operand", ["234.36", "quantity(2, 'month')", "1 / 4"])
async def test_currency_conversion_requires_the_resolved_source_currency(operand):
    service, _ = quantities_engine()
    with pytest.raises(ValueError, match=r"currency-valued input.*no source currency"):
        await service.execute(
            {
                "queries": [{"name": "fx", "domain": "financial", "view": "fx"}],
                "metrics": [
                    {
                        "name": "converted",
                        "expression": f"convert_currency({operand}, 'HKD', fx)",
                    }
                ],
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("derived", [False, True])
async def test_currency_conversion_replaces_the_source_unit_in_values_and_schema(
    derived,
):
    service, _ = quantities_engine()
    operand = "quantity(234.36, 'USD/month')"
    if derived:
        operand += " * 2 / 2"
    result = await service.execute(
        {
            "queries": [{"name": "fx", "domain": "financial", "view": "fx"}],
            "metrics": [
                {
                    "name": "converted",
                    "expression": f"convert_currency({operand}, 'HKD', fx)",
                }
            ],
        }
    )
    item = scalar_datasets(result)["converted"]
    shape = item["columns"]["value"]
    assert shape["unit"] == "currency"
    assert shape["currency"] == "HKD"
    assert shape["per_unit"] == "month"
    assert Decimal(item["rows"][0]["value"]) == Decimal("234.36") * Decimal("7.846")
    replay(result)
