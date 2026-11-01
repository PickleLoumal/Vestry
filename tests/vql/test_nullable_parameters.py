"""NULL validity is independent of finance parameters through SQL and reuse."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_lossless_value_contract import assert_exact_sources
from tests.vql.test_quantity_derivations import quantities_engine
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program, Query, ResultBundle, View


def nullable_service(*, population, dynamic, operation):
    service, _ = quantities_engine()
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        data["items"] = data["items"][: 0 if population == "empty" else 4]
        for i, row in enumerate(data["items"]):
            row.update(
                amount=None
                if population == "null" or (population == "mixed" and i % 2 == 0)
                else "24",
                rate="2",
                currency="HKD" if dynamic and i % 2 else "USD",
                frequency="year" if dynamic and i % 2 else "month",
            )
        return data

    def extract(data):
        for i, row in enumerate(data["items"]):
            for field in ("amount", "rate"):
                if row[field] is None:
                    continue
                yield EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label=field,
                    display_value=str(row[field]),
                    numeric_value=Decimal(row[field]),
                    unit="currency",
                    currency=row["currency"],
                    per_unit=row["frequency"]
                    if field == "rate" or operation != "duration"
                    else None,
                    locator=f"items.{i}.{field}",
                )

    money = {
        "type": "quantity",
        "unit": "currency",
        **({"currency_field": "currency"} if dynamic else {"currency": "USD"}),
    }
    cadence = (
        {
            "per_unit_field": "frequency",
            "per_unit_values": {"month": "month", "year": "year"},
        }
        if dynamic
        else {"per_unit": "month"}
    )
    service.catalog = Catalog(
        [
            replace(
                r,
                execute=read,
                extractors=(extract,),
                columns={
                    **r.columns,
                    "amount": {
                        **money,
                        **({} if operation == "duration" else cadence),
                        "nullable": True,
                    },
                    "rate": {**money, **cadence},
                    "frequency": {"type": "string"},
                },
            )
            if r is original
            else r
            for r in service.catalog._relations.values()
        ]
    )
    return service


@pytest.mark.parametrize("population", ["empty", "null", "mixed", "full"])
@pytest.mark.parametrize("dynamic", [False, True])
@pytest.mark.parametrize("operation", ["scale", "ratio", "convert", "duration"])
async def test_nullable_parameter_composition(population, dynamic, operation):
    service = nullable_service(
        population=population, dynamic=dynamic, operation=operation
    )
    derive = [
        {
            "name": "value",
            "op": "expression",
            "expression": "amount/rate"
            if operation == "duration"
            else "amount/amount"
            if operation == "ratio"
            else "amount*2",
        }
    ]
    if operation == "convert":
        derive += [
            {
                "name": "yearly",
                "op": "expression",
                "expression": "period_equivalent(value, 'year')",
            },
            {
                "name": "converted",
                "op": "expression",
                "expression": "convert_currency(yearly, 'HKD', fx)",
            },
        ]
    field = "converted" if operation == "convert" else "value"
    view = View(name="out", source="t", columns=[field], derive=derive)
    program = Program(
        queries=[
            Query(name="t", domain="transaction"),
            Query(name="fx", domain="financial", view="fx"),
        ],
        views=[view],
        outputs=["out"],
    )
    result = await service.execute_prepared(service.prepare(program))
    result = ResultBundle.model_validate_json(
        ResultBundle.model_validate(result).model_dump_json()
    ).model_dump(mode="json")
    shape = result["items"]["out"]["columns"][field]
    if operation == "convert":
        assert shape["currency"] == "HKD" and shape["per_unit"] == "year"
    elif operation == "ratio":
        assert shape["unit"] == "ratio"
    elif operation == "duration":
        assert (
            shape.get("unit") == "month"
            if not dynamic
            else shape["unit_field"] == "frequency"
        )
    else:
        assert shape["unit"] == "currency"
    assert_exact_sources(result, "out")
    next_view = View(
        name="out",
        source="saved",
        columns=["next"],
        derive=[{"name": "next", "op": "expression", "expression": f"{field}*2"}],
    )
    next_program = Program.model_validate(
        {"reuse": [{"name": "saved", "result_id": "saved"}]}
    ).model_copy(update={"views": [next_view]})
    copied = await service.execute_prepared(
        service.prepare(next_program, reused={"saved": (result, "out")})
    )
    before = scalar_datasets(result)["out"]["rows"]
    after = scalar_datasets(copied)["out"]["rows"]
    assert [None if r["next"] is None else Decimal(r["next"]) for r in after] == [
        None if r[field] is None else Decimal(r[field]) * 2 for r in before
    ]
    assert_exact_sources(copied, "out")


@pytest.mark.parametrize("population", ["null", "mixed", "full"])
@pytest.mark.parametrize("project", [False, True])
async def test_group_to_scalar_and_reuse_preserve_sql_type_coordinates(
    population, project
):
    service = nullable_service(population=population, dynamic=True, operation="scale")
    program = {
        "queries": [
            {"name": "t", "domain": "transaction"},
            {"name": "fx", "domain": "financial", "view": "fx"},
        ],
        "views": [
            {
                "name": "g",
                "source": "t",
                "group_by": ["currency"],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            },
            {
                "name": "usd",
                "source": "g",
                "where": [{"field": "currency", "value": "USD"}],
            },
            {
                "name": "out",
                "source": "m",
                "derive": [
                    {
                        "name": "converted",
                        "op": "expression",
                        "expression": "convert_currency(value, 'HKD', fx)",
                    }
                ],
            },
        ],
        "metrics": [{"name": "m", "expression": "usd.total*2"}],
        "outputs": ["out", "m", "g"],
    }
    if project:
        program["views"][0]["columns"] = ["total"]
    result = await service.execute(program)
    scalar = result["items"]["m"]["columns"]["value"]
    assert scalar["currency"] == "USD" and scalar["per_unit"] == "month"
    assert result["items"]["out"]["columns"]["converted"]["per_unit"] == "month"
    assert result["items"]["g"]["default_columns"] == (
        ["total"] if project else ["currency", "total"]
    )
    assert_exact_sources(result, "g")
    copied = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "saved", "result_id": "saved"}],
                    "views": [
                        {
                            "name": "usd",
                            "source": "saved",
                            "where": [{"field": "currency", "value": "USD"}],
                        }
                    ],
                    "metrics": [{"name": "m", "expression": "usd.total*2"}],
                    "outputs": ["m"],
                }
            ),
            reused={"saved": (result, "g")},
        )
    )
    assert scalar_datasets(copied)["m"]["rows"] == scalar_datasets(result)["m"]["rows"]
    copied_shape = copied["items"]["m"]["columns"]["value"]
    assert copied_shape["currency"] == "USD" and copied_shape["per_unit"] == "month"
    assert_exact_sources(copied, "m")


@pytest.mark.parametrize("operation", ["fx", "period"])
async def test_null_conversion_changes_only_its_declared_parameter(operation):
    service = nullable_service(population="null", dynamic=False, operation="scale")
    derivation = {
        "name": "value",
        "op": "expression",
        "expression": (
            "convert_currency(amount, 'HKD', fx)"
            if operation == "fx"
            else "period_equivalent(amount, 'year')"
        ),
    }
    result = await service.execute(
        {
            "queries": [
                {"name": "t", "domain": "transaction"},
                {"name": "fx", "domain": "financial", "view": "fx"},
            ],
            "views": [
                {
                    "name": "out",
                    "source": "t",
                    "derive": [derivation],
                    "columns": ["value"],
                }
            ],
            "outputs": ["out"],
        }
    )
    shape = result["items"]["out"]["columns"]["value"]
    assert shape["currency"] == ("HKD" if operation == "fx" else "USD")
    assert shape["per_unit"] == ("month" if operation == "fx" else "year")
    assert all(row["value"] is None for row in scalar_datasets(result)["out"]["rows"])
    assert_exact_sources(result, "out")


@pytest.mark.parametrize(
    "currency,mixed", [("USD", True), ("HKD", True), ("HKD", False)]
)
async def test_unmatched_fx_operand_remains_missing_through_composed_quantities(
    currency,
    mixed,
):
    from tests.support.vql_publication import NativeRuntime, returned_item

    service, _ = quantities_engine()
    tx = service.catalog.resolve("transaction")
    fx = service.catalog.resolve("financial", "fx")

    async def read(parameters):
        payload = await tx.execute(parameters)
        for row in payload["items"][-1:] if mixed else payload["items"]:
            row["currency"] = "HKD"
        return payload

    service.catalog = Catalog(
        [
            replace(
                tx,
                execute=read,
                columns={
                    **tx.columns,
                    "amount": {
                        "type": "quantity",
                        "currency_field": "currency",
                        "per_unit": "month",
                    },
                },
            ),
            replace(
                fx,
                columns={
                    **fx.columns,
                    "rate": {
                        "type": "quantity",
                        "currency_field": "quote_currency",
                        "per_unit_field": "base_currency",
                        "measure": "fx_rate",
                    },
                },
            ),
        ]
    )
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [
                {"name": "tx", "domain": "transaction"},
                {"name": "fx", "domain": "financial", "view": "fx"},
            ],
            "joins": [
                {
                    "name": "joined",
                    "left": "tx",
                    "right": "fx",
                    "on": {"currency": "base_currency"},
                    "how": "left",
                    "cardinality": "many_to_one",
                }
            ],
            "views": [
                {
                    "name": "converted",
                    "source": "joined",
                    "where": [
                        {
                            "field": "left.transaction_id",
                            "value": "t0" if currency == "USD" else "t4",
                        }
                    ],
                    "derive": [
                        {
                            "name": "hkd",
                            "op": "expression",
                            "expression": "left.amount * right.rate",
                        },
                        {
                            "name": "annual",
                            "op": "expression",
                            "expression": "period_equivalent(hkd, 'year')",
                        },
                        {
                            "name": "usd",
                            "op": "expression",
                            "expression": "convert_currency(annual, 'USD', fx)",
                        },
                    ],
                }
            ],
            "metrics": [{"name": "scalar", "expression": "converted.usd * 2"}],
            "outputs": ["converted", "scalar"],
        }
    )
    row = returned_item(result, "converted")["rows"][0]
    scalar = returned_item(result, "scalar")["rows"][0]["value"]
    if currency == "USD":
        assert Decimal(row["hkd"]["value"]) == Decimal("156.92")
        assert Decimal(row["annual"]["value"]) == Decimal("1883.04")
        # The shared FX contract rounds each selected rate to ten decimals.
        assert Decimal(row["usd"]["value"]) == Decimal("240.00000003768")
        assert Decimal(scalar["value"]) == Decimal("480.00000007536")
    else:
        for cell in [row[name] for name in ("right.rate", "hkd", "annual", "usd")] + [
            scalar
        ]:
            assert cell == {"ref": None, "value": None, "datatype": "missing"}
    assert row["left.amount"]["ref"]
    assert_exact_sources(runtime.bundles[-1], "converted")
