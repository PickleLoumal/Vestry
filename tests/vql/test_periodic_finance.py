"""Standard periodic finance through PostgreSQL, exact sources and proof replay."""

from decimal import Decimal

import numpy_financial as npf
import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime, returned_item
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.formula_semantics import (
    declared_quantity_signature,
    evaluate_decimal_expression,
    infer_formula_quantity_signature,
)
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine


def arguments(name, rate):
    if name == "fv":
        return [rate, "24", "-1000", "-10000"], [
            "ratio/month",
            "month",
            "HKD/month",
            "HKD",
        ]
    if name == "pv":
        return [rate, "24", "-1000", "0"], ["ratio/month", "month", "HKD/month", "HKD"]
    if name == "pmt":
        return [rate, "24", "10000", "0"], ["ratio/month", "month", "HKD", "HKD"]
    return [rate, "-1000", "10000", "0"], ["ratio/month", "HKD/month", "HKD", "HKD"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["fv", "pv", "pmt", "nper"])
@pytest.mark.parametrize("rate", ["0", "0.0033333333333333333333", "-0.001", "0.02"])
@pytest.mark.parametrize("when", [0, 1])
async def test_periodic_finance_matches_mature_reference_and_replays(name, rate, when):
    values, units = arguments(name, rate)
    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([]), session_scope=relational_session)
    )
    program = {
        "inputs": [
            {
                "kind": "assumption",
                "name": f"a{i}",
                "value": value,
                "unit": unit,
                "label": f"Scenario input {i}",
                "scenario_id": "cash_schedule",
            }
            for i, (value, unit) in enumerate(zip(values, units, strict=True))
        ],
        "metrics": [{"name": "result", "expression": f"{name}(a0,a1,a2,a3,{when})"}],
        "outputs": ["result"],
    }
    item = returned_item(await runtime.query(program), "result")
    actual = Decimal(str(item["rows"][0]["value"]["value"]))
    if rate == "0":
        # The installed NumPy Financial 1.0.0 nper zero-rate branch contradicts
        # its documented equation. Test the cash-flow identity independently.
        if name == "fv":
            residual = (
                actual + Decimal(values[3]) + Decimal(values[2]) * Decimal(values[1])
            )
        elif name == "pv":
            residual = (
                Decimal(values[3]) + actual + Decimal(values[2]) * Decimal(values[1])
            )
        elif name == "pmt":
            residual = (
                Decimal(values[3]) + Decimal(values[2]) + actual * Decimal(values[1])
            )
        else:
            residual = (
                Decimal(values[3]) + Decimal(values[2]) + Decimal(values[1]) * actual
            )
        assert abs(residual) < Decimal("1e-20")
    else:
        expected = getattr(npf, name)(*map(float, values), when=when)
        assert float(actual) == pytest.approx(float(expected), rel=1e-10)
    column = item["columns"]["value"]
    assert column["unit"] == ("month" if name == "nper" else "HKD")
    assert column.get("per_unit") == ("month" if name == "pmt" else None)
    answer = AnswerAttributor.compile_results(
        references=(item["ref"],), evidence=runtime.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked
    quantities = [
        fact.quantity for fact in answer.attribution.evidence if fact.quantity
    ]
    assert any(q.scenario_id == "cash_schedule" for q in quantities)
    assert len(runtime.run.freeze().formulas) >= 1


@pytest.mark.parametrize("name", ["fv", "pv", "pmt", "nper"])
def test_unperiodized_standard_inputs_and_optional_arguments(name):
    values, units = arguments(name, "0.01")
    units = (
        ["ratio", "count", "HKD", "HKD"]
        if name != "nper"
        else ["ratio", "HKD", "HKD", "HKD"]
    )
    arity = 4 if name == "fv" else 3
    expression = f"{name}({','.join('x' + str(i) for i in range(arity))})"
    signature = infer_formula_quantity_signature(
        expression, tuple(declared_quantity_signature(unit=u) for u in units[:arity])
    )
    assert signature[:2] == (
        ("count", "count") if name == "nper" else ("currency", "HKD")
    )
    actual, used, _ = evaluate_decimal_expression(
        expression, tuple(map(Decimal, values[:arity])), precision=38
    )
    assert used == set(range(arity))
    assert float(actual) == pytest.approx(
        float(getattr(npf, name)(*map(float, values[:arity]))), rel=1e-10
    )


@pytest.mark.parametrize(
    "expression,units,message",
    [
        (
            "fv(x0,x1,x2,x3)",
            ["ratio/year", "month", "HKD/month", "HKD"],
            "different payment periods",
        ),
        (
            "fv(x0,x1,x2,x3)",
            ["ratio/month", "month", "HKD/year", "HKD"],
            "cadences differ",
        ),
        (
            "fv(x0,x1,x2,x3)",
            ["percent/month", "month", "HKD/month", "HKD"],
            "decimal ratio",
        ),
        (
            "fv(x0,x1,x2,x3)",
            ["ratio/month", "month", "USD/month", "HKD"],
            "different identities",
        ),
        (
            "pmt(x0,x1,x2,x3)",
            ["ratio/month", "month", "HKD/month", "HKD"],
            "amount, not a rate",
        ),
        (
            "fv(x0,x1,x2,x3,2)",
            ["ratio/month", "month", "HKD/month", "HKD"],
            "payment timing",
        ),
        ("fv(x0,x1,x2)", ["ratio/month", "month", "HKD/month"], "takes 4 to 5"),
    ],
)
def test_periodic_finance_retains_currency_and_payment_basis(
    expression, units, message
):
    with pytest.raises(ValueError, match=message):
        infer_formula_quantity_signature(
            expression, tuple(declared_quantity_signature(unit=u) for u in units)
        )


@pytest.mark.asyncio
async def test_periodic_finance_vector_projection_preserves_two_thousand_sources():
    from tests.vql.test_domain_protocol import engine

    runtime = NativeRuntime(engine(n=2000, currencies=["HKD"])[0])
    item = returned_item(
        await runtime.query(
            {
                "queries": [{"name": "entries", "domain": "transaction"}],
                "views": [
                    {
                        "name": "projected",
                        "source": "entries",
                        "derive": [
                            {
                                "name": "future",
                                "op": "expression",
                                "expression": (
                                    "fv(0.01, quantity(12, 'month'), "
                                    "-amount/quantity(1, 'month'), 0)"
                                ),
                            }
                        ],
                        "columns": ["transaction_id", "amount", "future"],
                    }
                ],
                "outputs": ["projected"],
            }
        ),
        "projected",
    )
    assert len(item["rows"]) == 2000
    assert len({row["future"]["ref"] for row in item["rows"]}) == 2000
    for row in (item["rows"][0], item["rows"][-1]):
        payment = float(row["amount"]["value"])
        assert float(row["future"]["value"]) == pytest.approx(
            float(npf.fv(0.01, 12, -payment, 0)), rel=1e-10
        )
    answer = AnswerAttributor.compile_results(
        references=(item["ref"],), evidence=runtime.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked


@pytest.mark.asyncio
async def test_payment_reused_as_a_flow_reaches_the_same_target_with_all_inputs():
    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([]), session_scope=relational_session)
    )
    inputs = [
        {
            "kind": "assumption",
            "name": name,
            "value": value,
            "unit": unit,
            "label": name,
            "scenario_id": "funded_goal",
        }
        for name, value, unit in [
            ("rate", ".01", "ratio/month"),
            ("periods", "24", "month"),
            ("capital", "-10000", "HKD"),
            ("target", "100000", "HKD"),
        ]
    ]
    first = await runtime.query(
        {
            "inputs": inputs,
            "metrics": [
                {"name": "payment", "expression": "pmt(rate, periods, capital, target)"}
            ],
            "outputs": ["payment", "rate", "periods", "capital", "target"],
        }
    )
    second = await runtime.query(
        {
            "reuse": [
                {"name": name, "result_id": returned_item(first, name)["result_id"]}
                for name in ("payment", "rate", "periods", "capital", "target")
            ],
            "metrics": [
                {"name": "future", "expression": "fv(rate, periods, payment, capital)"},
                {
                    "name": "duration",
                    "expression": "nper(rate, payment, capital, target)",
                },
            ],
            "outputs": ["future", "duration"],
        }
    )
    future, duration = (
        returned_item(second, "future"),
        returned_item(second, "duration"),
    )
    assert abs(Decimal(str(future["rows"][0]["value"]["value"])) - 100000) < Decimal(
        "1e-20"
    )
    assert abs(Decimal(str(duration["rows"][0]["value"]["value"])) - 24) < Decimal(
        "1e-20"
    )
    assert duration["columns"]["value"]["unit"] == "month"
    answer = AnswerAttributor.compile_results(
        references=(future["ref"], duration["ref"]), evidence=runtime.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked
