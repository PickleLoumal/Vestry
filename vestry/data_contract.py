"""Logical fields declared by Pydantic domain models, independent of wire codecs."""

from collections.abc import Mapping
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
from types import UnionType
from typing import Annotated, Union, get_args, get_origin

from pydantic import BaseModel, TypeAdapter


def _numeric_annotation(annotation, path):
    """Read declared scalar semantics independently of JSON encoders."""
    origin, arguments = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        return _numeric_annotation(arguments[0], path)
    if origin in {Union, UnionType}:
        kinds = [
            _numeric_annotation(branch, path)
            for branch in arguments
            if branch is not type(None)
        ]
        kinds = [kind for kind in kinds if kind is not None]
        return (
            ("integer" if all(kind == "integer" for kind in kinds) else "number")
            if kinds and all(kinds)
            else False
        )
    if origin in {list, tuple, set, frozenset}:
        return _numeric_annotation(
            arguments[0], path[1:] if path and path[0] == "*" else path
        )
    if not path:
        return (
            "integer"
            if annotation is int
            else ("number" if annotation in {float, Decimal} else False)
        )
    if origin in {dict, Mapping}:
        return _numeric_annotation(arguments[1], path[1:])
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        for name, info in annotation.model_fields.items():
            alias = info.validation_alias
            key = alias if isinstance(alias, str) else info.alias or name
            if key == path[0]:
                return _numeric_annotation(info.annotation, path[1:])
    return None


def columns_for_model(model, path="", *, element=None, column_paths=None):
    """Publish field shapes before execution, including empty relations."""
    # Relation declarations specialize the returned shapes for their own units
    # and presentation. Keep the process-wide structural contract immutable.
    columns = deepcopy(_model_columns(model, path, element))
    for name, source in (column_paths or {}).items():
        columns[name] = columns.pop(source)
    return columns


@lru_cache(maxsize=256)
def _model_columns(model, path, element):
    schema = TypeAdapter(model).json_schema()

    def native_shape(node, name):
        kind = (
            "quantity"
            if any(key in node for key in ("unit", "unit_field", "currency_field"))
            else _numeric_annotation(
                model, tuple(p for p in (path + "." + name).split(".") if p)
            )
        )
        if not kind:
            return node
        return {
            **{
                key: value
                for key, value in node.items()
                if key not in {"type", "anyOf", "oneOf", "pattern", "format"}
            },
            "type": "quantity" if node.get("type") == "quantity" else kind,
            **(
                {"nullable": True}
                if any(branch.get("type") == "null" for branch in node.get("anyOf", []))
                else {}
            ),
        }

    def dereference(node):
        if "$ref" in node:
            return {
                **dereference(schema["$defs"][node["$ref"].rsplit("/", 1)[-1]]),
                **{k: v for k, v in node.items() if k != "$ref"},
            }
        if "anyOf" in node:
            choices = [n for n in node["anyOf"] if n.get("type") != "null"]
            if len(choices) == 1:
                return {
                    **dereference(choices[0]),
                    **{k: v for k, v in node.items() if k != "anyOf"},
                    "nullable": True,
                }
        if node.get("type") == "object" and "enum" in node.get("propertyNames", {}):
            return {
                **node,
                "properties": dict.fromkeys(
                    node["propertyNames"]["enum"], node["additionalProperties"]
                ),
            }
        return node

    node = schema
    for part in path.split(".") if path else []:
        node = dereference(node)
        node = node["items"] if part == "*" else node["properties"][part]
    node = dereference(node)
    if node.get("type") == "array":
        node = dereference(node["items"])
    if element is not None:
        return {
            element: {
                key: value
                for key, value in native_shape(node, "").items()
                if key != "title"
            }
        }

    def flatten(node, prefix="", nullable=False):
        node = dereference(node)
        nullable = nullable or node.get("nullable", False)
        variants = node.get("oneOf") or node.get("anyOf")
        if variants:
            branches = [
                flatten(variant, prefix, nullable)
                for variant in variants
                if variant.get("type") != "null"
            ]
            names = dict.fromkeys(name for branch in branches for name in branch)
            return {
                name: _union_field_shapes(
                    [branch[name] for branch in branches if name in branch],
                    nullable=any(name not in branch for branch in branches),
                )
                for name in names
            }
        result = {}
        for field_name, child in node.get("properties", {}).items():
            if child.get("x-vql-role") == "provenance":
                continue
            if field_name in {
                "query_scope",
                "scope_payload",
                "scope_fingerprint",
                "source_revision",
            }:
                continue
            child = dereference(child)
            if child.get("type") == "array":
                continue
            name = f"{prefix}.{field_name}".strip(".")
            child = native_shape(child, name)
            if child.get("type") == "object" and child.get("properties"):
                result.update(flatten(child, name, nullable))
            else:
                result[name] = {k: v for k, v in child.items() if k != "title"}
                if nullable:
                    result[name]["nullable"] = True
        return result

    return flatten(node)


def _union_field_shapes(shapes, *, nullable):
    """Project all union members, factoring their shared field definition."""
    common = {
        key: value
        for key, value in shapes[0].items()
        if all(key in shape and shape[key] == value for shape in shapes[1:])
    }
    choices = []
    for shape in shapes:
        choice = {key: value for key, value in shape.items() if key not in common}
        if choice not in choices:
            choices.append(choice)
    if all(set(choice) == {"const"} for choice in choices):
        common["enum"] = [choice["const"] for choice in choices]
    elif all(choices):
        common["anyOf"] = choices
    if nullable:
        common["nullable"] = True
    return common
