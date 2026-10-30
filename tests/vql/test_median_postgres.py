"""Exact ordered populations through native SQL, result publication and proofs."""

from dataclasses import replace
from decimal import Decimal, localcontext
from statistics import median

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine, extractor
from tests.vql.test_operator_composition_postgres import assert_proof
from vestry.vql.catalog import Catalog


def population(values, currencies=None):
    service, calls = engine(n=len(values), currencies=currencies)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        for row, value in zip(data["items"], values, strict=True):
            row["amount"] = value
        return data

    def observations(data):
        return [
            observation.model_copy(update={"locator": f"items.{i}.amount"})
            for i, row in enumerate(data["items"])
            if row["amount"] is not None
            for observation in extractor({"items": [row]})
        ]

    service.catalog = Catalog(
        [replace(original, execute=read, extractors=(observations,))]
    )
    return service, calls


@pytest.mark.parametrize("metric", [False, True])
@pytest.mark.parametrize(
    "values",
    [
        [],
        [None, None],
        ["0.1"],
        ["-8", "-2", "-5"],
        ["10", "2", "2", "-4"],
        [None, "1.1", "2.2", None],
        ["9007199254740992.001", "9007199254740992.003"],
        ["0.00000000000000000001", "0.00000000000000000002"],
    ],
)
async def test_exact_median_preserves_population_and_null_semantics(values, metric):
    service, calls = population(values)
    request = {"queries": [{"name": "t", "domain": "transaction"}]}
    if metric:
        request["metrics"] = [{"name": "out", "expression": "median(t.amount)"}]
    else:
        request["views"] = [
            {
                "name": "out",
                "source": "t",
                "aggregates": [{"name": "value", "op": "median", "field": "amount"}],
            }
        ]
    bundle = await service.execute(request)
    inputs = [Decimal(v) for v in values if v is not None]
    with localcontext() as context:
        context.prec = 38
        expected = median(inputs) if inputs else None
    actual = scalar_datasets(bundle)["out"]["rows"][0]["value"]
    assert (Decimal(actual) if actual is not None else None) == expected
    assert len(calls) == 1
    answer = assert_proof(bundle, "out")
    if inputs:
        reductions = [
            formula
            for formula in answer.attribution.formulas
            if formula.expression.startswith("median(")
        ]
        if len(inputs) > 1:
            assert len(reductions) == 1
            assert len(reductions[0].input_evidence_ids) == len(inputs)


async def test_median_grouping_filtering_having_and_metric_composition():
    values = ["-3", "0", "3", "9", "5", "11"]
    service, _ = population(values, currencies=["HKD", "USD"])
    bundle = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "g",
                    "source": "t",
                    "where": [{"field": "amount", "op": "gt", "value": 0}],
                    "group_by": ["currency"],
                    "aggregates": [
                        {"name": "value", "op": "median", "field": "amount"}
                    ],
                    "having": [{"field": "value", "op": "gt", "value": 3}],
                    "order_by": [{"field": "currency"}],
                },
                {
                    "name": "hkd",
                    "source": "t",
                    "where": [{"field": "currency", "op": "eq", "value": "HKD"}],
                },
            ],
            "metrics": [{"name": "doubled", "expression": "median(hkd.amount * 2)"}],
            "outputs": ["g", "doubled"],
        }
    )
    rows = scalar_datasets(bundle)["g"]["rows"]
    assert [(r["currency"], Decimal(r["value"])) for r in rows] == [
        ("HKD", Decimal(4)),
        ("USD", Decimal(10)),
    ]
    assert Decimal(scalar_datasets(bundle)["doubled"]["rows"][0]["value"]) == 6
    assert_proof(bundle, "g")
    assert_proof(bundle, "doubled")


async def test_median_does_not_make_mixed_currency_compatible():
    service, _ = population(["1", "3"], currencies=["HKD", "USD"])
    with pytest.raises(ValueError, match=r"currency|currencies|units|quantity"):
        await service.execute(
            {
                "queries": [{"name": "t", "domain": "transaction"}],
                "metrics": [{"name": "out", "expression": "median(t.amount)"}],
            }
        )
