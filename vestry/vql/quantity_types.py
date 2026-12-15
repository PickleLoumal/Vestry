"""Lift the canonical quantity algebra over source-owned SQL coordinates."""

from dataclasses import dataclass, field

from vestry.canonical_json import canonical_json_bytes
from vestry.quantities.formula_semantics import (
    QuantityParameter,
    declared_quantity_signature,
    infer_formula_quantity_signature,
)
from vestry.vql import VqlQueryError
from vestry.vql.catalog import column_label


@dataclass(frozen=True)
class ExpressionType:
    shape: dict
    # Output coordinate -> (operand ordinal, source field).
    coordinates: dict
    identities: dict = field(default_factory=dict)
    expression: str = ""
    location: str | None = None
    requires_instantiation: bool = False
    _instances: dict = field(default_factory=dict, compare=False, repr=False)

    def public_shape(self, source_coordinates=()):
        """Publish source columns; fact-owned parameters stay on their quantities."""
        shape = dict(self.shape)
        for key in ("unit", "currency", "per_unit"):
            coordinate = shape.get(key + "_field")
            if coordinate is None:
                continue
            ordinal, source = self.coordinates[coordinate]
            if source_coordinates:
                source = source_coordinates[ordinal].get(source, source)
            if source is None:
                shape.pop(key + "_field")
                shape.pop(key + "_values", None)
            else:
                shape[key + "_field"] = source
        return shape

    def instantiate(self, operands):
        """Specialize the canonical algebra once per concrete operand signature.

        Substitution alone cannot reduce a symbolic currency quotient: two
        independent coordinates can resolve to the same currency. Their concrete
        result is then a ratio, not an FX rate with equal numerator/denominator.
        """
        if self.requires_instantiation or not any(
            key in self.shape
            for key in ("unit", "unit_field", "currency", "currency_field")
        ):
            identity = tuple(
                tuple(
                    shape.get(key)
                    for key in ("unit", "currency", "per_unit", "measure")
                )
                for shape in operands
            )
            if identity not in self._instances:
                self._instances[identity] = expression_type(
                    self.expression,
                    operands,
                    location=self.location,
                ).shape
            return dict(self._instances[identity])
        return dict(self.shape)


def derived_shape(shape, name):
    """A computed field owns its presentation, alongside inherited type coordinates."""
    return {
        **{
            key: value
            for key, value in shape.items()
            if key not in {"label", "labels", "description", "title"}
        },
        "label": column_label(name),
    }


def aggregate_shape(shape, operation):
    source_label = shape.get("label") or column_label(operation.field or "records")
    return {
        **derived_shape(
            {"type": "quantity", "unit": "count"} if operation.op == "count" else shape,
            operation.name,
        ),
        "label": f"{operation.op.capitalize()} of {source_label}",
        "description": (
            f"{operation.op}({operation.field or '*'}) over selected members."
        ),
    }


def instantiate_aggregate(operation, inputs, shape, name):
    """Bind a reduction's type from its complete contributing source facts."""
    if operation.op == "count" or not inputs or all(item.literal for item in inputs):
        return shape
    signatures = {
        (
            *declared_quantity_signature(
                unit="currency" if item.currency else item.unit or "1",
                currency=item.currency,
                per_unit=item.per_unit,
            )[:4],
            item.measure,
        )
        for item in inputs
    }
    if len(signatures) != 1 or any(item.numeric_value is None for item in inputs):
        raise VqlQueryError(
            f"Aggregate {name}.{operation.name} over {operation.field!r} "
            f"requires compatible typed quantities; found "
            f"{sorted(signatures, key=str)!r} "
            "(dimension, unit, currency, cadence, measure). "
            "Group by those dimensions or explicitly convert before aggregation."
        )
    _dimension, unit, currency, per_unit, measure = next(iter(signatures))
    return {
        **shape,
        "unit": unit,
        "currency": currency,
        "per_unit": per_unit,
        "measure": measure,
    }


def conversion_shape(shape, operation):
    """A conversion replaces one type parameter, independently of cell validity."""
    key = "currency" if operation.op == "convert_currency" else "per_unit"
    result = {
        **derived_shape(shape, operation.name),
        "type": "quantity",
        key: getattr(operation, key),
    }
    result.pop(key + "_field", None)
    result.pop(key + "_values", None)
    if key == "currency":
        result["unit"] = "currency"
        result.pop("unit_field", None)
        result.pop("unit_values", None)
    return result


def numeric_shape(shape):
    return any(
        branch.get("type") in {"number", "integer", "quantity"}
        for branch in (shape, *shape.get("anyOf", []))
    )


def union_columns(branches):
    """Return the common published schema and the coordinates carried by each value."""
    columns = {}
    varying = []
    first = branches[0]
    if any(branch.keys() != first.keys() for branch in branches[1:]):
        raise ValueError("Union relations require the same named fields")
    for name in first:
        shapes = [branch[name] for branch in branches]
        template = shapes[0]
        numeric = all(numeric_shape(s) for s in shapes)
        kinds = (
            {
                (
                    s.get("type"),
                    frozenset(map(canonical_json_bytes, s.get("anyOf", ()))),
                )
                for s in shapes
            }
            if not numeric
            else set()
        )
        measures = {s["measure"] for s in shapes if s.get("measure") is not None}
        if (
            len(kinds) > 1
            or any(s.get("format") != template.get("format") for s in shapes[1:])
            or len(measures) > 1
        ):
            raise ValueError(f"Union field {name!r} has incompatible types or measures")
        shape = {
            key: value
            for key, value in template.items()
            if all(key in branch and branch[key] == value for branch in shapes[1:])
        }
        if not numeric and "anyOf" in template:
            # Equivalent alternatives can be serialized in a different order.
            shape["anyOf"] = template["anyOf"]
        if numeric and any(
            (s.get("type"), s.get("anyOf"))
            != (template.get("type"), template.get("anyOf"))
            for s in shapes[1:]
        ):
            shape.pop("anyOf", None)
            shape["type"] = (
                "quantity"
                if any(s.get("type") == "quantity" for s in shapes)
                else "number"
            )
        for key in ("unit", "currency", "per_unit"):
            attrs = (key, key + "_field", key + "_values")
            if any(
                any(other.get(attr) != template.get(attr) for attr in attrs)
                for other in shapes[1:]
            ) or (shape.get(attrs[1]) is not None and shape[attrs[1]] not in first):
                for attr in attrs:
                    shape.pop(attr, None)
                varying.append((name, key))
        if "label" not in shape and any("label" in s for s in shapes):
            shape["label"] = column_label(name)
        if any(s.get("nullable") for s in shapes):
            shape["nullable"] = True
        columns[name] = shape
    return columns, varying


def projected_columns(columns, selected):
    """A projected quantity retains its type coordinates as result metadata."""
    fields = dict.fromkeys(selected)
    for name in selected:
        for key in ("unit_field", "currency_field", "per_unit_field"):
            if key in columns[name]:
                fields[columns[name][key]] = None
    return {name: columns[name] for name in fields}


def filtered_columns(columns, predicates, *, identities=None):
    """Propagate SQL equality constraints into surviving quantity coordinates."""
    identities = identities or {}

    def equalities(predicate):
        if predicate.negate:
            return set()
        if predicate.op in {"and", "or"}:
            branches = [equalities(p) for p in predicate.predicates]
            if not branches:
                return set()
            combine = set.union if predicate.op == "and" else set.intersection
            return combine(*branches)
        if predicate.op == "eq" and isinstance(predicate.value, str):
            return {(predicate.field, predicate.value)}
        return set()

    values = {}
    for predicate in predicates:
        for field_name, value in equalities(predicate):
            identity = identities.get(field_name, field_name)
            values.setdefault(identity, set()).add(value)
    constants = {key: next(iter(v)) for key, v in values.items() if len(v) == 1}
    return specialized_columns(columns, constants, identities=identities)


def specialized_columns(columns, constants, *, identities=None):
    """Bind coordinates known by the producing relation or its SQL selection."""
    identities = identities or {}
    result = {}
    for name, original in columns.items():
        shape = dict(original)
        for key in ("unit", "currency", "per_unit"):
            field = shape.get(key + "_field")
            identity = identities.get(field, field)
            if field is not None and identity in constants:
                value = constants[identity]
                shape[key] = shape.pop(key + "_values", {}).get(value, value)
                shape.pop(key + "_field")
        result[name] = shape
    return result


def expression_shape(expression, shapes):
    """Public relation types refer to their existing operand coordinates."""
    return expression_type(expression, shapes).public_shape()


def field_quantity_shape(item, row, field_name, observations):
    """Read an owned field's concrete type, including its NULL type parameters."""
    from vestry.vql.value_bindings import cell_value

    column = item["columns"][field_name]
    shape = resolved_shape(
        column,
        {
            column[key]: cell_value(row, column[key], observations)
            for key in ("unit_field", "currency_field", "per_unit_field")
            if key in column
        },
    )
    observation = observations[row["cells"][field_name]]
    if observation.numeric_value is not None:
        shape.update(observation_quantity_shape(observation))
    return shape


def observation_quantity_shape(observation):
    """A quantity fact already owns its concrete unit parameters."""
    return {
        "type": "quantity",
        "unit": "currency" if observation.currency else observation.unit or "1",
        "currency": observation.currency,
        "per_unit": observation.per_unit,
        "measure": observation.measure,
    }


def resolved_shape(shape, coordinates):
    """Resolve SQL-owned type parameters without inferring from a nullable value."""
    shape = dict(shape)
    for key in ("unit", "currency", "per_unit"):
        source = shape.pop(key + "_field", None)
        values = shape.pop(key + "_values", {})
        if source is not None:
            value = coordinates[source]
            if value is not None:
                shape[key] = values.get(value, value)
    return shape


def expression_type(
    expression, shapes, *, identities=None, prefix="__quantity", location=None
):
    parameters, constants, signatures = {}, {}, []
    for index, shape in enumerate(shapes):
        if not any(
            branch.get("type") in {"number", "integer", "quantity"}
            for branch in (shape, *shape.get("anyOf", []))
        ):
            raise ValueError("Numeric expressions require numeric fields")
        if (shape.get("unit_field") and not shape.get("dimension")) or not any(
            shape.get(key)
            for key in ("unit", "unit_field", "currency", "currency_field")
        ):
            # A row-owned unit can select different dimensions, not just different
            # currencies. Bind the existing algebra from the selected source facts;
            # a nullable currency coordinate does not make every row monetary.
            return ExpressionType(
                {"type": "quantity"},
                {},
                expression=expression,
                location=location,
            )

        def coordinate(key, kind, *, shape=shape, index=index):
            field = shape.get(key + "_field")
            if field is None:
                return shape.get(key)
            identity = identities[index][field] if identities is not None else field
            parameter = QuantityParameter(kind, identity)
            parameters.setdefault(parameter, (index, field, shape.get(key + "_values")))
            if shape.get(key) is not None:
                constants.setdefault(parameter, set()).add(shape[key])
            return parameter

        currency = coordinate("currency", "currency")
        periods = shape.get("per_unit_values", {})
        per_unit = coordinate(
            "per_unit",
            "currency"
            if shape.get("measure") == "fx_rate"
            or (periods and all(len(key) == 3 and key.isupper() for key in periods))
            else "duration",
        )
        if currency is not None:
            signature = ("currency", currency, currency, per_unit, shape.get("measure"))
        elif shape.get("unit_field"):
            signature = (
                shape["dimension"],
                coordinate("unit", shape["dimension"]),
                None,
                per_unit,
                shape.get("measure"),
            )
        else:
            declared = declared_quantity_signature(unit=shape["unit"])
            signature = (
                *declared[:3],
                per_unit
                if "per_unit" in shape or "per_unit_field" in shape
                else declared[3],
                shape.get("measure"),
            )
        signatures.append(signature)

    bindings = {
        parameter: next(iter(values))
        for parameter, values in constants.items()
        if len(values) == 1
    }
    try:
        dimension, unit, currency, per_unit, measure = infer_formula_quantity_signature(
            expression, tuple(signatures), parameter_bindings=bindings
        )
    except ValueError as error:
        message = f"{location}: {error}" if location else str(error)
        raise VqlQueryError(message) from error
    shape, coordinates, identities = {"type": "quantity"}, {}, {}
    for key, value in {
        "unit": "currency" if dimension == "currency" else unit,
        "currency": currency,
        "per_unit": per_unit,
        "measure": measure,
    }.items():
        if isinstance(value, QuantityParameter):
            ordinal, field, values = parameters[value]
            target = f"{prefix}_{key}"
            shape[key + "_field"] = target
            if values is not None:
                shape[key + "_values"] = values
            coordinates[target] = (ordinal, field)
            identities[target] = value.coordinate
        elif value is not None:
            shape[key] = value
    if "unit_field" in shape:
        shape["dimension"] = dimension
    return ExpressionType(
        shape,
        coordinates,
        identities,
        expression,
        location,
        requires_instantiation=bool(parameters),
    )
