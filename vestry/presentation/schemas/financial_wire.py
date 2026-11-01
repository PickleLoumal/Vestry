"""Derive numeric HTTP views from the canonical exact financial contracts.

Domain/VQL values stay Decimal. HTTP views preserve the application's JSON-number
presentation contract. Pydantic owns field projection and JSON Schema generation;
financial business validators run only in the domain owner, not in this view.
"""

from decimal import Decimal
from functools import cache, reduce
from operator import or_
from types import UnionType
from typing import Annotated, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, create_model


@cache
def financial_wire_type(annotation):
    if annotation is Decimal:
        return float
    origin = get_origin(annotation)
    if origin in (Union, UnionType):
        return reduce(or_, (financial_wire_type(item) for item in get_args(annotation)))
    if origin is Annotated:
        value, *metadata = get_args(annotation)
        return Annotated[(financial_wire_type(value), *metadata)]
    if origin in (list, dict, tuple):
        return origin[tuple(financial_wire_type(item) for item in get_args(annotation))]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        annotation.model_rebuild()
        fields = {}
        for name, field in annotation.model_fields.items():
            definition = field.asdict()
            if isinstance(definition["attributes"].get("default"), Decimal):
                definition["attributes"]["default"] = float(
                    definition["attributes"]["default"]
                )
            fields[name] = Annotated[
                (
                    financial_wire_type(definition["annotation"]),
                    *definition["metadata"],
                    Field(**definition["attributes"]),
                )
            ]
        return create_model(
            annotation.__name__,
            __config__=ConfigDict(
                **{**annotation.model_config, "from_attributes": True}
            ),
            __module__=__name__,
            __doc__=annotation.__doc__,
            **fields,
        )
    return annotation
