"""Compile the Draft 2020-12 meta-schema once for tool contract validation.

The schema and format rules remain owned by python-jsonschema. The native
validator resolves their references once at compilation instead of rebuilding
and traversing a Python resolver for every nested tool-schema keyword.
"""
from __future__ import annotations

from functools import lru_cache, partial
from typing import Any

import jsonschema_rs
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from jsonschema_specifications import REGISTRY


@lru_cache(maxsize=1)
def _meta_validator() -> jsonschema_rs.Draft202012Validator:
    checker = Draft202012Validator.FORMAT_CHECKER
    # These are the formats used by the official meta-schemas. Passing them
    # explicitly also preserves python-jsonschema's behavior when an optional
    # format dependency is absent, instead of adopting native format defaults.
    formats = {
        name: partial(checker.conforms, format=name)
        for name in ("uri", "uri-reference", "regex")
    }
    return jsonschema_rs.Draft202012Validator(
        Draft202012Validator.META_SCHEMA,
        registry=jsonschema_rs.Registry(
            [(uri, resource.contents) for uri, resource in REGISTRY.items()]
        ),
        formats=formats,
        validate_formats=True,
        offline=True,
    )


def check_tool_schema(schema: Any) -> None:
    """Validate the entire schema; retain the caller's SchemaError boundary."""
    try:
        _meta_validator().validate(schema)
    except jsonschema_rs.ValidationError as error:
        raise SchemaError(
            error.message,
            path=error.instance_path,
            schema_path=error.schema_path,
        ) from error
