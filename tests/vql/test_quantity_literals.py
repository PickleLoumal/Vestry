"""Unit-bearing constants compose with the same SQL and evidence graph."""

from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from tests.vql.test_native_sources_postgres import replay
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.formula_semantics import (
    evaluate_decimal_expression,
    infer_formula_quantity_signature,
)
from vestry.attribution.posthoc_verification import verify_answer_snapshot


@pytest.mark.parametrize(
    "expression, value, unit, per_unit",
    [
        ("quantity(6, 'month')", "6", "month", None),
        ("quantity(-12.340, 'HKD')", "-12.340", "HKD", None),
        ("quantity(3, 'percent/year')", "3", "percent", "year"),
        ("quantity(1e-10, 'HKD/month')", "1e-10", "HKD", "month"),
        ("quantity(60, 'HKD') / quantity(6, 'month')", "10", "HKD", "month"),
        ("quantity(100, 'HKD') / quantity(20, 'HKD/month')", "5", "month", None),
    ],
)
@pytest.mark.asyncio
async def test_typed_constant_sql_proof_and_publication(
    expression, value, unit, per_unit
):
    runtime = NativeRuntime(engine()[0])
    result = await runtime.query(
        {"metrics": [{"name": "constant", "expression": expression}]}
    )
    field = returned_item(result, "constant")["rows"][0]["value"]
    fact = runtime.run.reference_index().evidence_for_reference(field["ref"])
    assert fact.quantity.decimal_value == Decimal(value)
    assert fact.quantity.canonical_unit == unit
    assert fact.quantity.per_unit == per_unit
    assert fact.quantity.semantic_role == "formula_constant"
    replay(result.bundle)
    answer = AnswerAttributor.compile(
        raw_markdown=field["answer_token"], evidence=runtime.run.freeze()
    )
    verified = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert verified.status == "passed", verified.model_dump_json()


@pytest.mark.asyncio
async def test_amount_rate_duration_preserve_source_and_return_months():
    service, reads = engine(n=12)
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [
                {
                    "name": "monthly",
                    "expression": "sum(tx.amount) / quantity(6, 'month')",
                },
                {"name": "coverage", "expression": "sum(tx.amount) / monthly"},
                {"name": "share", "expression": "sum(tx.amount) / sum(tx.amount)"},
            ],
            "outputs": ["monthly", "coverage", "share"],
        }
    )
    assert len(reads) == 1
    index = runtime.run.reference_index()
    coverage = returned_item(result, "coverage")["rows"][0]["value"]
    quantity = index.evidence_for_reference(coverage["ref"]).quantity
    assert quantity.decimal_value == 6
    assert quantity.canonical_unit == "month"
    share = returned_item(result, "share")["rows"][0]["value"]
    assert index.evidence_for_reference(share["ref"]).quantity.dimension == "ratio"
    replay(result.bundle)
    answer = AnswerAttributor.compile(
        raw_markdown="可覆盖 " + coverage["answer_token"] + "。",
        evidence=runtime.run.freeze(),
    )
    bound_ids = {
        binding.evidence_id
        for edge in answer.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    assert bound_ids == {index.evidence_for_reference(coverage["ref"]).evidence_id}


@pytest.mark.asyncio
async def test_literal_composes_in_row_expression_and_rate_conversion():
    runtime = NativeRuntime(engine()[0])
    result = await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "monthly",
                    "source": "tx",
                    "derive": [
                        {
                            "name": "rate",
                            "op": "expression",
                            "expression": "amount / quantity(6, 'month')",
                        }
                    ],
                }
            ],
            "metrics": [
                {
                    "name": "annual",
                    "expression": "sum(period_equivalent(monthly.rate, 'year'))",
                }
            ],
        }
    )
    value = returned_item(result, "annual")["rows"][0]["value"]
    fact = runtime.run.reference_index().evidence_for_reference(value["ref"])
    assert fact.quantity.decimal_value == 20
    assert fact.quantity.per_unit == "year"
    replay(result.bundle)


@pytest.mark.parametrize(
    "expression",
    [
        "quantity(x0, 'month')",
        "quantity(True, 'month')",
        "quantity(6, 'a/b/c')",
        "quantity(6)",
        "quantity(6, unit='month')",
    ],
)
def test_constructor_is_not_a_measurement_cast(expression):
    with pytest.raises(ValueError):
        infer_formula_quantity_signature(expression, ())
    with pytest.raises(ValueError):
        evaluate_decimal_expression(expression, ())

def test_pricing_basis_literals_cancel_only_when_the_unit_matches():
    expression = "quantity(6, 'EUR/seat') * quantity(3, 'seat')"
    assert infer_formula_quantity_signature(expression, ())[:4] == ("currency", "EUR", "EUR", None)
    assert evaluate_decimal_expression(expression, ())[0] == 18
    with pytest.raises(ValueError, match="Unresolved product units"):
        infer_formula_quantity_signature(expression.replace("'seat'", "'ticket'"), ())
