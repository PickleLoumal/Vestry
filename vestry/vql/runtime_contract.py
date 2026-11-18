"""The public coding-runtime result, separate from host-owned evidence storage."""


def result_column(schema):
    """Result metadata describes values; validation rules belong to discovery."""
    constraints = {
        "pattern",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "multipleOf",
        "default",
        "examples",
        "title",
    }
    return {
        key: [result_column(branch) for branch in value]
        if key in {"anyOf", "oneOf", "allOf"}
        else result_column(value)
        if key in {"items", "additionalProperties"} and isinstance(value, dict)
        else value
        for key, value in schema.items()
        if key not in constraints
    }
