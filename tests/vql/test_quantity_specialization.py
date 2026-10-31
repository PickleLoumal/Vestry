"""Specialize symbolic quantity expressions with their actual source types."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.catalog import Catalog
from vestry.vql.quantity_types import expression_type


def test_known_currency_coordinate_reduces_with_same_currency_monthly_rate():
    compiled = expression_type(
        "x0 / x1",
        [
            {
                "type": "quantity",
                "unit": "currency",
                "currency_field": "currency",
                "currency": "HKD",
            },
            {
                "type": "quantity",
                "unit": "currency",
                "currency": "HKD",
                "per_unit": "month",
            },
        ],
    )
    assert compiled.shape == {"type": "quantity", "unit": "month"}


def test_independent_known_currencies_do_not_cancel_by_shared_field_name():
    with pytest.raises(ValueError, match="Unresolved product units"):
        expression_type(
            "x0 / x1",
            [
                {
                    "type": "quantity",
                    "unit": "currency",
                    "currency_field": "currency",
                    "currency": "USD",
                },
                {
                    "type": "quantity",
                    "unit": "currency",
                    "currency_field": "currency",
                    "currency": "HKD",
                    "per_unit": "month",
                },
            ],
            identities=[
                {"currency": "account_currency"},
                {"currency": "expense_currency"},
            ],
        )


@pytest.mark.parametrize("known_left", [False, True])
def test_joined_currency_coordinate_uses_its_known_operand_binding(known_left):
    compiled = expression_type(
        "x0 * x1",
        [
            {
                "type": "quantity",
                "unit": "currency",
                "currency_field": "left.currency",
                **({"currency": "USD"} if known_left else {}),
                "per_unit": "month",
            },
            {
                "type": "quantity",
                "unit": "currency",
                "currency_field": "right.quote",
                "currency": "HKD",
                "per_unit_field": "right.base",
                "per_unit": "USD",
                "measure": "fx_rate",
            },
        ],
        identities=[
            {"left.currency": "joined_base"},
            {"right.base": "joined_base", "right.quote": "quote"},
        ],
    )
    assert compiled.shape == {
        "type": "quantity",
        "unit": "currency",
        "currency": "HKD",
        "per_unit": "month",
    }


@pytest.mark.parametrize("left,right", [("HKD", "HKD"), ("CNY", "CNY"), ("USD", "HKD")])
def test_currency_quotient_specializes_before_publication(left, right):
    compiled = expression_type(
        "x0 / x1",
        [
            {"type": "quantity", "unit": "currency", "currency_field": field}
            for field in ("left_currency", "right_currency")
        ],
    )
    concrete = compiled.instantiate(
        [{"type": "quantity", "unit": "currency", "currency": c} for c in (left, right)]
    )
    if left == right:
        assert concrete == {"type": "quantity", "unit": "ratio"}
    else:
        assert concrete == {
            "type": "quantity",
            "unit": "currency",
            "currency": left,
            "per_unit": right,
            "measure": "fx_rate",
        }


@pytest.mark.parametrize("right_dynamic", [False, True])
@pytest.mark.parametrize("per_unit", [None, "month"])
@pytest.mark.parametrize(
    "expression,unit",
    [
        ("ratio_to_percent(x0 / x1)", "percent"),
        ("percent_to_ratio(ratio_to_percent(x0 / x1))", "ratio"),
        ("ratio_to_percent((x0 / x1) ** 2)", "percent"),
    ],
)
def test_percentage_consumers_unify_source_currency_parameters(
    right_dynamic, per_unit, expression, unit
):
    compiled = expression_type(
        expression,
        [
            {
                "type": "quantity",
                "unit": "currency",
                "currency_field": "left",
                "per_unit": per_unit,
            },
            {
                "type": "quantity",
                "unit": "currency",
                "per_unit": per_unit,
                **(
                    {"currency_field": "right"}
                    if right_dynamic
                    else {"currency": "HKD"}
                ),
            },
        ],
    )
    assert compiled.shape == {"type": "quantity", "unit": unit}
    assert compiled.instantiate(
        [
            {
                "type": "quantity",
                "unit": "currency",
                "currency": "HKD",
                "per_unit": per_unit,
            }
        ]
        * 2
    ) == {"type": "quantity", "unit": unit}
    with pytest.raises(ValueError):
        compiled.instantiate(
            [
                {
                    "type": "quantity",
                    "unit": "currency",
                    "currency": currency,
                    "per_unit": per_unit,
                }
                for currency in ("USD", "HKD")
            ]
        )


@pytest.mark.parametrize(
    "expression,output",
    [
        (expression, {"type": "quantity", "unit": "currency", "currency": "HKD"})
        for expression in (
            "fv(x0 / x1, 12, 0, -x2)",
            "pv(x0 / x1, 12, -x2)",
            "pmt(x0 / x1, 12, -x2)",
        )
    ]
    + [("nper(x0 / x1, -x2, x1)", {"type": "quantity", "unit": "count"})],
)
def test_periodic_rate_consumers_unify_source_currency_parameters(expression, output):
    money = {"type": "quantity", "unit": "currency", "currency": "HKD"}
    compiled = expression_type(
        expression,
        [
            {"type": "quantity", "unit": "currency", "currency_field": "currency"},
            money,
            money,
        ],
    )
    assert compiled.instantiate([money, money, money]) == output
    with pytest.raises(ValueError, match="rate is a decimal ratio"):
        compiled.instantiate([{**money, "currency": "USD"}, money, money])


def test_installment_money_fields_share_the_source_currency_before_reading():
    columns = build_catalog(None).resolve("installment").columns
    for name in (
        "amount",
        "fee_amount",
        "repayment_total",
        "principal_total",
        "fee_total",
        "fee_per_period",
        "regular_payment_amount",
        "final_payment_amount",
        "paid_amount",
        "remaining_amount",
        "remaining_principal",
        "remaining_fee",
        "payment_amount",
    ):
        assert columns[name]["type"] == "quantity", name
        assert columns[name]["currency_field"] == "currency", name
    shape = expression_type(
        "ratio_to_percent(x0 / x1)",
        [columns["fee_total"], columns["principal_total"]],
    )
    assert shape.shape == {"type": "quantity", "unit": "percent"}


@pytest.mark.asyncio
@pytest.mark.parametrize("reused", [False, True])
@pytest.mark.parametrize(
    "expression,other_currencies,unit",
    [
        ("amount / other", ["HKD", "CNY", "USD", "HKD"], None),
        (
            "ratio_to_percent(amount / other)",
            ["HKD", "CNY", "HKD", "CNY"],
            "percent",
        ),
        (
            "percent_to_ratio(ratio_to_percent(amount / other))",
            ["HKD", "CNY", "HKD", "CNY"],
            "ratio",
        ),
        (
            "ratio_to_percent(amount / other)",
            ["HKD", "CNY", "USD", "HKD"],
            "error",
        ),
    ],
)
async def test_row_quotient_preserves_same_and_cross_currency_proofs(
    reused, expression, other_currencies, unit
):
    service, calls = engine(n=4, currencies=["HKD", "CNY"])
    relation = service.catalog.resolve("transaction")

    async def read(arguments):
        data = await relation.execute(arguments)
        for index, row in enumerate(data["items"]):
            row.update(other="2", other_currency=other_currencies[index])
        return data

    def extract(data):
        yield from relation.extractors[0](data)
        for i, row in enumerate(data["items"]):
            yield EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Other amount",
                display_value=f"2 {row['other_currency']}",
                numeric_value=Decimal(2),
                unit=row["other_currency"],
                currency=row["other_currency"],
                locator=f"items.{i}.other",
                metadata={"source_currency_locator": f"items.{i}.other_currency"},
            )

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=read,
                extractors=(extract,),
                columns={
                    **relation.columns,
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency_field": "currency",
                    },
                    "other": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency_field": "other_currency",
                    },
                    "other_currency": {"type": "string"},
                },
            )
        ]
    )
    runtime = NativeRuntime(service)
    source = {"queries": [{"name": "source", "domain": "transaction"}]}
    if reused:
        publication = await runtime.query(source)
        source = {
            "reuse": [
                {
                    "name": "source",
                    "result_id": returned_item(publication, "source")["result_id"],
                }
            ]
        }
    program = {
        **source,
        "views": [
            {
                "name": "quotients",
                "source": "source",
                "derive": [
                    {
                        "name": "quotient",
                        "op": "expression",
                        "expression": expression,
                    },
                ],
                "columns": ["transaction_id", "quotient"],
            }
        ],
        "outputs": ["quotients"],
    }
    if unit == "error":
        with pytest.raises(ValueError, match="requires ratio, got currency"):
            await runtime.query(program)
        return
    publication = await runtime.query(program)
    index = runtime.run.reference_index()
    for row in returned_item(publication, "quotients")["rows"]:
        i = int(row["transaction_id"]["value"][1:])
        quantity = index.evidence_for_reference(row["quotient"]["ref"]).quantity
        scale = 100 if unit == "percent" else 1
        assert quantity.decimal_value == Decimal(i + 1) / 2 * scale
        dimension = "percentage" if unit == "percent" else unit
        assert quantity.dimension == (dimension or ("ratio" if i < 2 else "currency"))
        assert quantity.measure == (None if unit or i < 2 else "fx_rate")
    assert len(calls) == 1
    answer = AnswerAttributor.compile_results(
        references=(returned_item(publication, "quotients")["ref"],),
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", [
        (item.evidence_id, item.reason_codes, item.checks)
        for item in checked.evidence
        if item.status != "passed"
    ]
