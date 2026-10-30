"""Explicit scale conversions accept unit-one values without type wrappers."""

from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.formula_semantics import (
    SCALAR_QUANTITY_SIGNATURE,
    evaluate_decimal_expression,
    infer_formula_quantity_signature,
    quantity_signatures_compatible,
)
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql.sdk.ledger_client import _decode_result
from vestry.vql.sdk.ledger_client.presentation import format_quantity_display


@pytest.mark.parametrize(
    "expression, value, unit, expected",
    [
        ("ratio_to_percent(x0)", "0.15", "percent", "15"),
        ("percent_to_ratio(x0)", "15", "ratio", "0.15"),
        ("ratio_to_percent(percent_to_ratio(x0))", "15", "percent", "15"),
        ("percent_to_ratio(ratio_to_percent(x0))", "0.15", "ratio", "0.15"),
    ],
)
def test_explicit_scale_is_owned_by_the_conversion(expression, value, unit, expected):
    signature = infer_formula_quantity_signature(
        expression, (SCALAR_QUANTITY_SIGNATURE,)
    )
    assert signature == (
        "percentage" if unit == "percent" else "ratio",
        unit,
        None,
        None,
        None,
    )
    result, used, _ = evaluate_decimal_expression(expression, (Decimal(value),))
    assert result == Decimal(expected)
    assert used == {0}


@pytest.mark.parametrize("function", ["ratio_to_percent", "percent_to_ratio"])
@pytest.mark.parametrize(
    "signature",
    [("currency", "HKD", "HKD", None, None), ("duration", "month", None, None, None)],
)
def test_scale_conversion_does_not_relabel_financial_dimensions(function, signature):
    with pytest.raises(ValueError, match="requires"):
        infer_formula_quantity_signature(f"{function}(x0)", (signature,))


def test_basis_points_are_not_scale_one_decimal_rates():
    basis_points = ("rate", "bps", None, "year", None)
    decimal_rate = ("rate", "rate", None, "year", None)
    assert not quantity_signatures_compatible(basis_points, decimal_rate)
    with pytest.raises(ValueError, match="requires ratio"):
        infer_formula_quantity_signature("ratio_to_percent(x0)", (basis_points,))
    with pytest.raises(ValueError, match="Percentage display"):
        format_quantity_display(
            Decimal(300),
            unit="bps",
            currency=None,
            per_unit="year",
            format_spec=".1%",
        )


@pytest.mark.asyncio
async def test_sql_and_answer_preserve_scalar_assumption_and_scale():
    runtime = NativeRuntime(engine()[0])
    result = await runtime.query(
        {
            "inputs": [
                {
                    "name": "fraction",
                    "kind": "assumption",
                    "value": "0.15",
                    "unit": "1",
                    "label": "Proposed savings fraction",
                    "scenario_id": "savings_choice",
                }
            ],
            "metrics": [
                {"name": "percent", "expression": "ratio_to_percent(fraction)"},
                {"name": "literal", "expression": "ratio_to_percent(0.15)"},
                {"name": "restored", "expression": "percent_to_ratio(percent)"},
            ],
            "outputs": ["fraction", "percent", "literal", "restored"],
        }
    )
    cells = {
        name: returned_item(result, name)["rows"][0]["value"]
        for name in ("fraction", "percent", "literal", "restored")
    }
    index = runtime.run.reference_index()
    percent = index.evidence_for_reference(cells["percent"]["ref"])
    assert percent.quantity.decimal_value == 15
    assert percent.quantity.canonical_unit == "percent"
    assert percent.kind == "calculation"
    assert percent.metadata["value_kind"] == "simulation"
    assert percent.quantity.scenario_id == "savings_choice"
    restored = index.evidence_for_reference(cells["restored"]["ref"])
    assert restored.quantity.decimal_value == Decimal(".15")
    assert restored.quantity.canonical_unit == "ratio"
    assert restored.quantity.scenario_id == "savings_choice"
    answer = AnswerAttributor.compile(
        raw_markdown=" ".join(cell["answer_token"] for cell in cells.values()),
        evidence=runtime.run.freeze(),
    )
    report = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert report.status == "passed", report.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize("unit", ["ratio", "rate", "multiple", "x"])
@pytest.mark.parametrize("period", [None, "year"])
async def test_decimal_ratio_family_has_one_calculation_and_display_identity(
    unit, period
):
    runtime = NativeRuntime(engine()[0])
    declared_unit = unit + (f"/{period}" if period else "")
    publication = await runtime.query(
        {
            "inputs": [
                {
                    "name": "return_assumption",
                    "kind": "assumption",
                    "value": "0.03",
                    "unit": declared_unit,
                    "label": "Proposed return",
                    "scenario_id": "allocation",
                }
            ],
            "metrics": [
                {
                    "name": "percent",
                    "expression": "ratio_to_percent(return_assumption)",
                }
            ],
            "outputs": ["return_assumption", "percent"],
        }
    )
    decoded = _decode_result(publication.result)
    source = decoded["items"]["return_assumption"]["rows"][0]["value"]
    converted = decoded["items"]["percent"]["rows"][0]["value"]
    display = "3.0%" + (f"/{period}" if period else "")
    assert source.format(".1%") == f"[{display}](value:{source.ref})"
    assert converted.format(".1f") == f"[{display}](value:{converted.ref})"
    index = runtime.run.reference_index()
    fact = index.evidence_for_reference(source.ref)
    assert fact.quantity.decimal_value == Decimal(".03")
    assert fact.quantity.per_unit == period
    assert fact.quantity.scenario_id == "allocation"
    answer = AnswerAttributor.compile(
        raw_markdown=f"Return {source:.1%}; equivalent {converted:.1f}.",
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked.model_dump_json()
