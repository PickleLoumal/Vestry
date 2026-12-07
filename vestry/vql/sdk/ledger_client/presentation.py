"""One portable presentation implementation for source-owned VQL quantities."""

import re
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext

DECIMAL_RATIO_UNITS = frozenset({"1", "scalar", "ratio", "multiple", "x", "rate"})


def value_link(reference: str, display: str) -> str:
    """Encode a selected source and its display as one Markdown occurrence."""
    label = re.sub(r"([\\\[\]*_`&<>~$|])", r"\\\1", display)
    label = label.replace("\r", "&#13;").replace("\n", "&#10;")
    return f"[{label}](value:{reference})"


def format_quantity_display(
    value: Decimal,
    *,
    unit: str,
    currency: str | None,
    per_unit: str | None,
    format_spec: str | None,
    scale: str = "units",
) -> str:
    """Apply presentation only; preserve the exact quantity, sign and cadence."""
    exponent, suffix = {
        "units": (0, ""),
        "thousands": (3, " thousand"),
        "millions": (6, " million"),
        "万": (4, "万"),
        "亿": (8, "亿"),
    }[scale]
    spec = format_spec if format_spec is not None else ",.2f"
    if spec.endswith("%"):
        if exponent or unit not in DECIMAL_RATIO_UNITS | {"percent"}:
            raise ValueError("Percentage display requires an unscaled ratio quantity")
        if unit == "percent":
            value = value.scaleb(-2)
        unit_suffix = ""
    else:
        unit_suffix = (
            "%"
            if unit == "percent"
            else " pp"
            if unit == "percentage_point"
            else ""
            if unit in DECIMAL_RATIO_UNITS | {"count"}
            else " " + unit.removeprefix("count:")
        )
    with localcontext() as context:
        context.prec = max(context.prec, len(value.as_tuple().digits))
        context.rounding = ROUND_HALF_UP if currency else ROUND_HALF_EVEN
        number = format(value.scaleb(-exponent), spec)
    cadence = f"/{per_unit}" if per_unit else ""
    return number + suffix + unit_suffix + cadence
