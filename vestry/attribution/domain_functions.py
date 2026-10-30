"""Replay one captured input collection through its canonical domain function.

Output fields share that collection identity. The verifier invokes the function
once and selects values with their producer-owned types, including null states.
"""

from datetime import date
from decimal import Decimal

from pydantic import validate_call

from vestry.ledger.budget_forecast import budget_scope_forecast
from vestry.ledger.budget_pace import BudgetHistoryMonth, BudgetPaceCalculator
from vestry.ledger.budget_statistics import BudgetStatistics


def _budget_pace(arguments):
    return BudgetPaceCalculator.calculate(
        period_start=date.fromisoformat(arguments["period_start"]),
        period_end=date.fromisoformat(arguments["period_end"]),
        as_of_date=date.fromisoformat(arguments["as_of_date"]),
        currency=arguments["currency"],
        total_amount=Decimal(arguments["total_amount"]),
        spent=Decimal(arguments["spent"]),
        fixed_allowance=Decimal(arguments["fixed_allowance"]),
        fixed_spend=Decimal(arguments["fixed_spend"]),
        history=[
            BudgetHistoryMonth(
                month_start=date.fromisoformat(month["month_start"]),
                daily_total_spend=tuple(map(Decimal, month["daily_total_spend"])),
                daily_fixed_spend=tuple(map(Decimal, month["daily_fixed_spend"])),
            )
            for month in arguments["history"]
        ],
    )


_replay_forecast = validate_call(budget_scope_forecast)


def _budget_forecast(arguments):
    arguments = dict(arguments)
    if arguments["commitments"] is not None:
        arguments["commitments"] = [
            {
                **item,
                "amount": Decimal(item["amount"]),
                "due_date": date.fromisoformat(item["due_date"]),
            }
            for item in arguments["commitments"]
        ]
    return _replay_forecast(**arguments)["pace"]


def _budget_statistics(arguments):
    return BudgetStatistics.calculate(
        currency=arguments["currency"],
        monthly_amounts={
            month: Decimal(amount)
            for month, amount in arguments["monthly_amounts"].items()
        },
    )


FUNCTIONS = {
    "budget-pace-v1": (_budget_pace, BudgetPaceCalculator.output_units),
    "budget-forecast-v1": (_budget_forecast, BudgetPaceCalculator.output_units),
    "budget-statistics-v1": (_budget_statistics, BudgetStatistics.output_units),
}


def verify_domain_function(formula, output, inputs, invocations):
    source = inputs[0]
    request = source.structured
    function, units = FUNCTIONS[request["evaluator_version"]]
    if source.evidence_id not in invocations:
        invocations[source.evidence_id] = function(request["arguments"])
    value = invocations[source.evidence_id][formula.output_path]
    unit = units[formula.output_path]
    if value is None or unit in {"date", "string"}:
        return output.literal is not None and (
            output.literal.datatype == ("null" if value is None else unit)
            and output.literal.lexical_value
            == ("null" if value is None else str(value))
        )
    quantity = output.quantity
    from vestry.attribution.formula_semantics import declared_quantity_signature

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
