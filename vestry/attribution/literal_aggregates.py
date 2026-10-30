"""Independent Arrow replay of ordered literal aggregates."""

from datetime import date, datetime

import pyarrow as pa
import pyarrow.compute as pc


def literal_extremum(literals, operation):
    kinds = {value.datatype for value in literals}
    if len(kinds) != 1 or "null" in kinds:
        raise ValueError("Literal extrema require one non-null input datatype")
    kind = next(iter(kinds))
    convert = {
        "date": date.fromisoformat,
        "datetime": datetime.fromisoformat,
        "boolean": lambda text: text == "true",
    }.get(kind, str)
    value = pc.min_max(pa.array([convert(v.lexical_value) for v in literals])).as_py()[
        operation
    ]
    return (
        value.isoformat()
        if isinstance(value, (date, datetime))
        else str(value).lower()
        if isinstance(value, bool)
        else str(value)
    )


def verify_literal_extremum(formula, output, inputs):
    if output.literal is None or any(item.literal is None for item in inputs):
        raise ValueError("Literal extrema require literal output and inputs")
    literals = [item.literal for item in inputs]
    return output.literal.datatype == literals[
        0
    ].datatype and output.literal.lexical_value == literal_extremum(
        literals, formula.operation
    )
