"""Bind immutable captured cells to the canonical SQL expression graph."""

import json
from datetime import UTC, date, datetime

from ibis.expr import datatypes as dt


def cell_value(row, field, observations):
    observation = observations.get(row["cells"].get(field))
    if observation is None:
        return None
    if observation.numeric_value is not None:
        return observation.numeric_value
    if observation.structured is not None:
        return observation.structured
    if observation.literal:
        if observation.literal.datatype == "null":
            return None
        if observation.literal.datatype == "boolean":
            return observation.literal.lexical_value == "true"
        if observation.literal.datatype == "date":
            return date.fromisoformat(observation.literal.lexical_value)
        if observation.literal.datatype == "datetime":
            instant = datetime.fromisoformat(observation.literal.lexical_value)
            return instant.astimezone(UTC) if instant.tzinfo else instant
        return observation.literal.lexical_value
    return observation.display_value


def column_dtype(shape):
    if "type" not in shape:
        shape = next(
            (
                branch
                for branch in shape.get("anyOf", [])
                if branch.get("type") != "null"
            ),
            shape,
        )
    kind = shape.get("type")
    if kind in {"object", "array"}:
        return dt.json
    if kind in {"number", "integer", "quantity"}:
        return dt.Decimal()
    if kind == "boolean":
        return dt.boolean
    if kind in {None, "string", "null"}:
        return {"date": dt.date, "date-time": dt.Timestamp(timezone="UTC")}.get(
            shape.get("format"), dt.string
        )
    raise ValueError(f"Unsupported VQL column data type {kind!r}")


def _column(values, shape):
    dtype = column_dtype(shape)
    if dtype == dt.json:
        return dtype, [
            json.dumps(value) if value is not None else None for value in values
        ]
    if any(value is not None for value in values):
        dtype = dt.infer(values).value_type
    return dtype, values
