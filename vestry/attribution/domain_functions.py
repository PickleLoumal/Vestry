"""Replay one captured input collection through its canonical domain function.

Output fields share that collection identity. The verifier invokes the function
once and selects values with their producer-owned types, including null states.
"""

from decimal import Decimal

from vestry.attribution.budget_formula_v1 import CAPTURED_FORMULAS
from vestry.domain.cash_projection import VERSION as PROJECTION_VERSION
from vestry.domain.cash_projection import projection_result, replay_projection
from vestry.ledger.budget_forecast import FORECAST_OUTPUT_UNITS, replay_budget_forecast
from vestry.ledger.budget_statistics import BudgetStatistics


def _budget_statistics(arguments):
    return BudgetStatistics.calculate(
        currency=arguments["currency"],
        monthly_amounts={
            month: Decimal(amount)
            for month, amount in arguments["monthly_amounts"].items()
        },
    )


FUNCTIONS = {
    **CAPTURED_FORMULAS,
    PROJECTION_VERSION: (replay_projection, projection_result),
    "budget-forecast-v2": (replay_budget_forecast, FORECAST_OUTPUT_UNITS),
    "budget-statistics-v1": (_budget_statistics, BudgetStatistics.output_units),
}


def verify_domain_function(formula, output, inputs, invocations):
    source = inputs[0]
    request = source.structured
    function, units = FUNCTIONS[request["evaluator_version"]]
    if source.evidence_id not in invocations:
        invocations[source.evidence_id] = function(request["arguments"])
    report = invocations[source.evidence_id]
    if callable(units):
        value, unit = units(report, formula.output_path)
    else:
        value, unit = report[formula.output_path], units[formula.output_path]
    if value is None or unit in {"date", "string"}:
        return output.literal is not None and (
            output.literal.datatype == ("null" if value is None else unit)
            and output.literal.lexical_value
            == ("null" if value is None else str(value))
        )
    quantity = output.quantity
    from vestry.quantities.formula_semantics import declared_quantity_signature

    dimension, canonical_unit, currency, per_unit, _ = declared_quantity_signature(
        unit=unit.replace("currency", request["arguments"]["currency"])
    )
    return quantity is not None and (
        quantity.decimal_value == Decimal(str(value))
        and quantity.dimension == dimension
        and quantity.canonical_unit == canonical_unit
        and quantity.currency == currency
        and quantity.per_unit == per_unit
    )
