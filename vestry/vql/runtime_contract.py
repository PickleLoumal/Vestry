"""The public coding-runtime result, separate from host-owned evidence storage."""

import ast
from functools import cache
from importlib import import_module
from inspect import getdoc, getsource, signature

from vestry.vql.sdk import ledger_client


def _type_reference(value):
    """Describe the installed type without exporting its implementation."""
    tree = ast.parse(getsource(value))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = node.body[:1] if ast.get_docstring(node, clean=False) else []
            node.body = [*doc, ast.Expr(value=ast.Constant(value=Ellipsis))]
    return ast.unparse(tree)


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


@cache
def python_api_reference(*, writable):
    """One generated native code contract; no remote grammar discovery."""
    names = (
        "describe",
        "query",
        "scalar",
        "reference",
        *(("write",) if writable else ()),
    )
    modules = [ledger_client.Program.__module__]
    if writable:
        modules.append(ledger_client.Write.__module__)
    definitions = [getsource(import_module(name)) for name in modules]
    definitions.append(_type_reference(ledger_client.SourceReference))
    definitions.extend(
        _type_reference(getattr(ledger_client, name))
        for name in (
            "RuntimeValueCell",
            "RuntimeMissingCell",
            "RuntimeTable",
            "RuntimeResult",
            "RuntimeOperation",
            "RuntimeCatalog",
        )
    )
    methods = [
        f"def {name}{signature(getattr(ledger_client, name))}:\n"
        f'    """{getdoc(getattr(ledger_client, name))}"""\n'
        for name in names
    ]
    rendered = "\n".join([*methods, *definitions])
    public_types = sorted(
        (
            (f"{value.__module__}.{value.__qualname__}", name)
            for name, value in vars(ledger_client).items()
            if isinstance(value, type)
            and value.__module__.startswith(ledger_client.__name__)
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
    for qualified_name, public_name in public_types:
        rendered = rendered.replace(qualified_name, public_name)
    return rendered
