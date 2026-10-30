"""PostgreSQL owns Decimal arithmetic, without recursively expanded SQL trees."""

import ibis
from ibis.expr import datatypes as dt


@ibis.udf.scalar.builtin(name="round")
def numeric_round(value: dt.decimal, places: dt.int32) -> dt.decimal: ...


@ibis.udf.scalar.builtin(name="power")
def numeric_power(base: dt.decimal, exponent: dt.decimal) -> dt.decimal: ...


@ibis.udf.scalar.builtin(name="ln")
def numeric_ln(value: dt.decimal) -> dt.decimal: ...


@ibis.udf.scalar.builtin(name="exp")
def numeric_exp(value: dt.decimal) -> dt.decimal: ...


@ibis.udf.scalar.builtin(name="vestry_decimal_round", database="public")
def decimal_round(value: dt.decimal, places: dt.int32) -> dt.decimal:
    """Round halfway ties to the even decimal digit in PostgreSQL."""
    ...


@ibis.udf.scalar.builtin(name="vestry_decimal_quotient", database="public")
def _decimal_quotient(
    total: dt.decimal, count: dt.decimal, precision: dt.int32, half_up: dt.boolean
) -> dt.decimal: ...


def decimal_quotient(
    total, count, *, null_on_zero=True, rounding_mode="ROUND_HALF_EVEN", precision=38
):
    """Compose one database call with the owning Decimal precision and rounding."""
    return _decimal_quotient(
        total.cast(dt.decimal),
        (count.nullif(0) if null_on_zero else count).cast(dt.decimal),
        precision,
        rounding_mode == "ROUND_HALF_UP",
    )


def decimal_median(column):
    """Exact midpoint over the ordered non-null PostgreSQL numeric population.

    percentile_cont returns double precision, including for NUMERIC inputs.
    Keep the middle observations numeric through the existing Ibis aggregate.
    """
    ordered = column.collect(order_by=column)
    count = column.count()
    return decimal_quotient(
        ordered[(count - 1) // 2] + ordered[count // 2], ibis.literal(2)
    )
