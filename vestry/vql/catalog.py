"""Native relation catalog. No agent, transport or application dependencies."""

from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from vestry.vql.runtime_contract import result_column

if TYPE_CHECKING:
    from vestry.vql.contracts import ScenarioRevision
    from vestry.vql.native_plan import NativeSource

SCHEMA_BASE = "vql://schemas/"


def dynamic_value_schema(schema):
    """Normalize an explicitly declared JSON map without truthiness shortcuts."""
    declared = schema.get("additionalProperties", False)
    if declared is False:
        return None
    return {} if declared is True else declared


def qualified_columns(columns, prefix):
    """Qualify fields and their financial coordinates as one namespace."""
    return {
        prefix + name: {
            **shape,
            **{
                coordinate: prefix + shape[coordinate]
                for coordinate in ("unit_field", "currency_field", "per_unit_field")
                if coordinate in shape
            },
        }
        for name, shape in columns.items()
    }


def parameter_schema(model: type[BaseModel]):
    """VQL publishes the model field names, including for DTOs shared with HTTP."""
    return model.model_json_schema(by_alias=False)


def schema_resource(document, name):
    """Distribute one complete Pydantic contract with local reusable $defs."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_BASE + name,
        **_schema_without_titles(document),
    }


def _schema_without_titles(value):
    """Pydantic repeats every property name in a title; it is not a constraint."""
    if not isinstance(value, dict):
        return value
    result = {key: item for key, item in value.items() if key != "title"}
    for key in ("properties", "$defs", "patternProperties", "dependentSchemas"):
        if key in result:
            result[key] = {
                name: _schema_without_titles(item) for name, item in result[key].items()
            }
    for key in (
        "items",
        "additionalProperties",
        "contains",
        "not",
        "if",
        "then",
        "else",
        "propertyNames",
        "unevaluatedProperties",
        "unevaluatedItems",
    ):
        if key in result:
            result[key] = _schema_without_titles(result[key])
    for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
        if key in result:
            result[key] = [_schema_without_titles(item) for item in result[key]]
    return result


@dataclass(frozen=True, kw_only=True)
class ParentColumn:
    name: str
    rows: str
    field: str
    schema: Mapping[str, Any]
    key: bool = True


@dataclass(frozen=True, kw_only=True)
class ResultShape:
    domain: str
    producer: str
    extractors: tuple[Callable, ...]
    rows: str
    keys: tuple[str, ...]
    meaning: str
    columns: Mapping[str, dict[str, Any]]
    default_columns: tuple[str, ...]
    column_paths: Mapping[str, str] = field(default_factory=dict)
    column_references: Mapping[str, str] = field(default_factory=dict)
    parents: tuple[ParentColumn, ...] = ()
    element: str | None = None
    # Derivations over large date series are materialized only for bound cells.
    cell_extractor: Callable | None = None

    def __post_init__(self):
        object.__setattr__(
            self,
            "columns",
            {name: result_column(schema) for name, schema in self.columns.items()},
        )

    @property
    def grain(self):
        return [parent.name for parent in self.parents if parent.key] + list(self.keys)


@dataclass(frozen=True, kw_only=True)
class Relation(ResultShape):
    view: str
    parameters: type[BaseModel]
    execute: Callable[[BaseModel], Awaitable["dict[str, Any] | NativeSource"]]
    # Only an owned immutable producer capture can supply a revision basis.
    revise: Callable[[dict, "ScenarioRevision"], tuple[BaseModel, dict]] | None = None
    parameter_defaults: Mapping[str, Callable[[], Any]] = field(default_factory=dict)
    effect: Literal["read", "projection", "external", "rehearsal"] = "read"
    effect_when_present: str | None = None
    temporal_basis: str = "current_state"
    execution: Literal["relation", "function"] = "function"

    # A detail source can span the entire journal. Interactive callers must
    # select the rows they want to publish before the source is opened.
    detail_output: bool = False

    # An exact projection of a full function capture with the same bound arguments.
    projection_from: tuple[str, Callable[[dict, dict], dict]] | None = None

    def bound_effect(self, parameters: BaseModel):
        if (
            self.effect_when_present is not None
            and getattr(parameters, self.effect_when_present) is None
        ):
            return "read"
        return self.effect

    @property
    def required_parameters(self):
        return [
            name
            for name, value in self.parameters.model_fields.items()
            if value.is_required() and name not in self.parameter_defaults
        ]

    def parameter_schema(self):
        schema = parameter_schema(self.parameters)
        if "required" in schema:
            schema["required"] = self.required_parameters
        return schema

    def describe(self):
        return {
            "domain": self.domain,
            "view": self.view,
            "effect": self.effect,
            **(
                {"effect_when_present": self.effect_when_present}
                if self.effect_when_present is not None
                else {}
            ),
            "execution": "field_planned"
            if getattr(self.execute, "relation", None)
            else self.execution,
            **(
                {"relational_fields": sorted(self.execute.native_fields)}
                if getattr(self.execute, "relation", None)
                else {}
            ),
            **({"detail_output": True} if self.detail_output else {}),
            "temporal_basis": self.temporal_basis,
            "parameters": schema_resource(
                self.parameter_schema(), f"relation/{self.domain}/{self.view}"
            ),
            "columns": dict(self.columns),
            "default_columns": list(self.default_columns),
            "grain": self.grain,
            "meaning": self.meaning,
        }


class Catalog:
    def __init__(self, relations, *, parameter_defaults=None):
        self._relations = {}
        for relation in relations:
            if parameter_defaults:
                relation = replace(
                    relation,
                    parameter_defaults={
                        **relation.parameter_defaults,
                        **{
                            name: factory
                            for name, factory in parameter_defaults.items()
                            if name in relation.parameters.model_fields
                        },
                    },
                )
            key = (relation.domain, relation.view)
            if key in self._relations:
                raise ValueError(f"Duplicate VQL relation: {key}")
            self._relations[key] = relation

    def resolve(self, domain, view="default"):
        try:
            return self._relations[domain, view]
        except KeyError as exc:
            available = [name for owner, name in self._relations if owner == domain]
            choices = (
                f"views for {domain}: {', '.join(available)}"
                if available
                else "domains: "
                + ", ".join(dict.fromkeys(owner for owner, _ in self._relations))
            )
            raise ValueError(
                f"Unknown VQL relation: {domain}.{view}; {choices}"
            ) from exc

    def __iter__(self):
        return iter(self._relations.values())


@dataclass(frozen=True, kw_only=True)
class Command(ResultShape):
    action: str
    parameters: type[BaseModel]
    execute: Callable[[BaseModel], AbstractAsyncContextManager[dict[str, Any]]]
    results: Mapping[str, ResultShape] = field(default_factory=dict)
    prepare: Callable | None = None
    batch_field: str | None = None

    def describe(self):
        return {
            "domain": self.domain,
            "action": self.action,
            "execution": "direct_write",
            "parameters": schema_resource(
                parameter_schema(self.parameters),
                f"command/{self.domain}/{self.action}",
            ),
            "meaning": self.meaning,
            "columns": dict(self.columns),
            "default_columns": list(self.default_columns),
            "grain": list(self.keys),
            "results": {
                name: {
                    "columns": dict(result.columns),
                    "grain": result.grain,
                    "meaning": result.meaning,
                }
                for name, result in self.results.items()
            },
        }


def command_schema(commands):
    """Advertise command selectors. The domain catalog owns each parameter schema."""
    from vestry.vql.contracts import Write

    envelope = Write.model_json_schema()
    actions = {}
    for command in commands:
        actions.setdefault(command.domain, []).append(command.action)
    properties = envelope["properties"]
    properties["domain"]["enum"] = sorted(actions)
    properties["action"]["description"] = ". ".join(
        f"{domain}: {', '.join(sorted(names))}"
        for domain, names in sorted(actions.items())
    )
    properties["parameters"]["description"] = (
        "Fields of the selected command. Use "
        "vql_describe with domain and action for its parameter schema."
    )
    return _schema_without_titles(envelope)


def describe_catalog(
    catalog,
    commands,
    *,
    domain=None,
    view=None,
    action=None,
):
    """Describe contracts independently of permission to execute a command."""
    if (view is not None or action is not None) and domain is None:
        raise ValueError("A view or action requires a domain")
    if view is not None and action is not None:
        raise ValueError("Select a read view or a write action")

    result = {"protocol": "vql/1", "relations": {}, "commands": {}}
    if view is not None:
        result["relations"][f"{domain}.{view}"] = catalog.resolve(
            domain, view
        ).describe()
        return result
    if action is not None:
        for command in commands:
            if (command.domain, command.action) == (domain, action):
                result["commands"][f"{domain}.{action}"] = command.describe()
                return result
        raise ValueError(f"Unknown VQL command: {domain}.{action}")

    if domain is None:
        from vestry.vql.contracts import Selection

        result["selection"] = schema_resource(parameter_schema(Selection), "selection")

    domains = set()
    for kind, operations, selector in (
        ("relations", catalog, "view"),
        ("commands", commands, "action"),
    ):
        for operation in operations:
            if domain is not None:
                domains.add(operation.domain)
                if operation.domain != domain:
                    continue
            name = getattr(operation, selector)
            result[kind][f"{operation.domain}.{name}"] = {
                "domain": operation.domain,
                selector: name,
                "meaning": operation.meaning,
            }
            if domain is not None and kind == "relations":
                result[kind][f"{operation.domain}.{name}"]["default_columns"] = list(
                    operation.default_columns
                )
    if domain is not None and domain not in domains:
        raise ValueError(
            f"Unknown VQL domain {domain!r}. "
            f"Available domains: {', '.join(sorted(domains))}"
        )
    return result


def column_label(field):
    return field.rsplit(".", 1)[-1].replace("_", " ").capitalize()
