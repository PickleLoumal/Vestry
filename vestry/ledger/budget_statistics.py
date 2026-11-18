"""Complete-calendar spending distributions and their captured inputs."""

from decimal import Decimal
from statistics import mean, pstdev, quantiles
from typing import ClassVar

from vestry.ledger.currencies import quantize_currency_amount


class BudgetStatistics:
    output_units: ClassVar[dict[str, str]] = {
        "mean_amount": "currency/month",
        "three_month_average_amount": "currency/month",
        "standard_deviation_amount": "currency/month",
        "coefficient_of_variation": "ratio",
        "p50_amount": "currency/month",
        "p75_amount": "currency/month",
        "p90_amount": "currency/month",
        "p95_amount": "currency/month",
        "sample_month_count": "month",
        "active_months": "month",
        "zero_months": "month",
    }

    @staticmethod
    def calculate(*, monthly_amounts: dict[str, Decimal], currency: str):
        # Calendar construction owns missing-month zeroes. Retain that complete
        # ordered population, rather than treating recorded months as a sample.
        months = sorted(monthly_amounts)
        values = [monthly_amounts[month] for month in months]
        average = mean(values)
        deviation = pstdev(values)
        cuts = (
            quantiles(values, n=20, method="inclusive")
            if len(values) > 1
            else [values[0]] * 19
        )

        def money(value):
            return quantize_currency_amount(value, currency)

        active = sum(value > 0 for value in values)
        return {
            "months": months,
            "mean_amount": money(average),
            "three_month_average_amount": money(mean(values[-3:])),
            "standard_deviation_amount": money(deviation),
            "coefficient_of_variation": (
                round(float(deviation / average), 4) if average > 0 else None
            ),
            **{
                f"p{percent}_amount": money(cuts[percent // 5 - 1])
                for percent in (50, 75, 90, 95)
            },
            "sample_month_count": len(values),
            "active_months": active,
            "zero_months": len(values) - active,
            "calculation": {
                "evaluator_version": "budget-statistics-v1",
                "arguments": {
                    "currency": currency,
                    "monthly_amounts": {
                        month: str(monthly_amounts[month]) for month in months
                    },
                },
            },
        }
