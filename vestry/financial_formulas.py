"""Periodic cash-flow equations shared by SQL execution and Decimal provenance.

NumPy Financial conventions: rate is decimal per payment period; payments and
capital use cash-in/cash-out signs. when=0 is period end, when=1 period beginning.
The zero-rate equations are the mathematical limits, not error recovery.
https://numpy.org/numpy-financial/latest/_api_stubs/numpy_financial.fv.html
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PeriodicFormula:
    minimum_arguments: int
    expression: str
    zero_rate_expression: str


def nper_has_finite_solution(rate, payment, present, future, when):
    """Real, unique finite domain of the periodic cash-flow equation.

    Arithmetic and Boolean operators work on both Decimal values and Ibis
    expressions, so execution and provenance use the same mathematical domain.
    A positive logarithm argument requires numerator and denominator to have
    the same nonzero sign. At zero interest the equation is linear.
    """
    payment_term = payment * (1 + rate * when)
    numerator = payment_term - future * rate
    denominator = present * rate + payment_term
    same_sign = ((numerator > 0) & (denominator > 0)) | (
        (numerator < 0) & (denominator < 0)
    )
    return ((rate == 0) & (payment != 0)) | ((rate != 0) & (rate > -1) & same_sign)


# x0=rate, x4=when. Argument ordering follows NumPy Financial.
PERIODIC_FORMULAS = {
    "fv": PeriodicFormula(
        4,
        "-x3*(1+x0)**x1 - x2*(1+x0*x4)*((1+x0)**x1-1)/x0",
        "-x3-x2*x1",
    ),
    "pv": PeriodicFormula(
        3,
        "-(x3+x2*(1+x0*x4)*((1+x0)**x1-1)/x0)/((1+x0)**x1)",
        "-x3-x2*x1",
    ),
    "pmt": PeriodicFormula(
        3,
        "-(x3+x2*(1+x0)**x1)*x0/((1+x0*x4)*((1+x0)**x1-1))",
        "-(x3+x2)/x1",
    ),
    "nper": PeriodicFormula(
        3,
        "ln((x1*(1+x0*x4)-x3*x0)/(x2*x0+x1*(1+x0*x4)))/ln(1+x0)",
        "-(x3+x2)/x1",
    ),
}

PERIODIC_FORMULA_SYNTAX = (
    "Periodic finance: fv(rate, nper, pmt, pv, when=0), "
    "pv(rate, nper, pmt, fv=0, when=0), "
    "pmt(rate, nper, pv, fv=0, when=0), "
    "nper(rate, pmt, pv, fv=0, when=0); arguments are positional. "
    "rate is the decimal return per payment period. nper accepts a typed duration "
    "or number of payments; recurring payment cadence and duration agree. "
    "when is literal 0 for period end or 1 for beginning. Cash received is positive, "
    "cash paid/invested is negative. Zero interest uses the linear cash-flow limit. "
    "For example fv(0.04/12, quantity(51, 'month'), -monthly_saving, -capital) "
    "returns wealth; pmt(0.04/12, quantity(51, 'month'), -capital, target) returns "
    "the signed monthly contribution. nper returns the payment cadence's duration "
    "or a count for unperiodized payments. "
    "When no unique finite real period solves the cash-flow equation, nper "
    "returns a calculated null (undefined) with its expression and input sources. "
)
