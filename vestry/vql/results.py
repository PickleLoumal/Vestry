"""Canonical VQL result construction shared by reads and committed writes."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from datetime import datetime
from decimal import Decimal
from functools import cached_property
from uuid import uuid4

import pyarrow as pa
import pyarrow.compute as pc
from pydantic_core import to_jsonable_python

from vestry.attribution.anchors import fact_anchor, result_anchor, value_anchor
from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceDerivationInput,
    EvidenceReference,
    LiteralSemanticKey,
)
from vestry.attribution.scope import (
    ScopePool,
    canonical_scope_payload,
    scope_fingerprint,
)
from vestry.attribution.source_locator import (
    canonical_observation_locator,
    resolve_source_locator_context,
)
from vestry.attribution.tool_evidence import EvidenceObservation, observation_identity
from vestry.quantities.display import format_currency
from vestry.vql.catalog import column_label, dynamic_value_schema
from vestry.vql.coordinates import field_reference
from vestry.vql.field_context import (
    ScopeProjector,
    factor_context,
    field_origin,
    observation_context,
)
from vestry.vql.observation_storage import observation_records, pack_observations
from vestry.vql.quantity_types import projected_columns
from vestry.vql.runtime_contract import literal_column

OBSERVATION_SOURCE_LOCATORS = (
    "count_source_locator",
    "source_scope_locator",
    "source_text_locator",
    "source_result_locator",
    "source_currency_locator",
    "vql_result_locator",
)


def bind_view_scope(source, view):
    """Bind a view to the logical operations used to select its source rows."""
    fields = {"derive", "where"}
    if not (view.aggregates or view.group_by):
        fields.update(("order_by", "limit"))
    selection = view.model_dump(mode="json", include=fields)
    return {
        **source,
        "result_id": uuid4().hex,
        "scope": {
            **source["scope"],
            "operators": [*source["scope"].get("operators", ()), selection],
        },
    }


def project_view_columns(item, view, evidence_fields):
    if view.columns is None:
        return item
    selected = [field for field in view.columns if field in evidence_fields]
    columns = projected_columns(item["columns"], selected)
    return {
        **item,
        "columns": columns,
        "default_columns": selected,
        "rows": [
            {**row, "cells": {f: row["cells"][f] for f in columns if f in row["cells"]}}
            for row in item["rows"]
        ],
    }


def combined_result_status(*inputs, has_data):
    """Empty sources responded successfully; unusable sources affect availability."""
    states = {item["availability"] for item in inputs}
    if states == {"unavailable"}:
        availability = "unavailable"
    elif states & {"partial", "unavailable"}:
        availability = "partial"
    elif "empty" in states and (not has_data or states == {"empty"}):
        availability = "empty"
    else:
        availability = "available"
    return {
        "availability": availability,
        "coverage": "complete"
        if all(item["coverage"] == "complete" for item in inputs)
        else "partial",
    }


class ObservationMap(dict):
    """Materialize literal cells when a consumer actually dereferences them.

    Numeric extractors and contextual evidence remain eager. Deferred cells have
    no formula/state inputs; iteration exposes materialized evidence only, so
    sealing an output never expands unrelated group-key or filter literals.
    """

    def __init__(self):
        super().__init__()
        self.deferred = {}
        self.additional_origins = {}

    def __missing__(self, key):
        factory = self.deferred.pop(key)
        value = factory()
        origins = list(value.metadata.get("field_origins", ()))
        extra = [
            origin
            for origin in self.additional_origins.pop(key, ())
            if origin not in origins
        ]
        if extra:
            value = value.model_copy(
                update={
                    "metadata": {**value.metadata, "field_origins": origins + extra}
                }
            )
        self[key] = value
        return value

    def get(self, key, default=None):
        return self[key] if key in self or key in self.deferred else default


def metadata_source_locators(metadata):
    for key in OBSERVATION_SOURCE_LOCATORS:
        if path := metadata.get(key):
            yield path
    yield from metadata.get("state_input_locators", ())


def dependency_closure(required, inputs):
    """Visit each owned observation once, including non-arithmetic state inputs."""
    pending = list(required)
    while pending:
        for path in inputs(pending.pop()):
            if path not in required:
                required.add(path)
                pending.append(path)
    return required


def observation_inputs(observations, path):
    if isinstance(observations, ObservationMap) and path in observations.deferred:
        return
    observation = observations[path]
    if observation.derivation:
        for operand in observation.derivation.inputs:
            if operand.locator:
                yield operand.locator
    for locator in (observation.metadata or {}).get("state_input_locators", ()):
        if locator in observations:
            yield locator


def contextual_observations(observations):
    return {
        path
        for path, observation in observations.items()
        if (
            observation.kind == "context"
            and not observation.literal
            and observation.structured is None
        )
        or (
            observation.metadata
            and observation.metadata.get("count_source_locator")
            and not observation.metadata.get("vql_result_locator")
        )
    }


def bind_captured_evidence(bundle, evidence_id_for_source, *, records=None):
    """Reuse captured facts before reconstructing their typed observations."""
    bindings = dict(bundle.get("evidence_bindings", {}))
    for observation in observation_records(bundle) if records is None else records:
        identity = (observation.get("metadata") or {}).get("source_identity")
        if identity and (evidence_id := evidence_id_for_source(identity)) is not None:
            bindings[observation["locator"]] = evidence_id
    return {**bundle, "evidence_bindings": bindings} if bindings else bundle


def result_observations(bundle, *, records=None):
    """Bind every returned field and its dependency closure.

    Intermediate relations are execution data, not additional answer outputs.
    Display defaults belong to presentation; they cannot restrict the evidence
    available to a coding caller. Derived outputs include their operands even
    when those operands are not themselves returned columns.
    """
    bindings = bundle.get("evidence_bindings", {})
    result = []
    for value in observation_records(bundle) if records is None else records:
        locator = value["locator"]
        if locator in bindings:
            result.append(
                EvidenceReference(locator=locator, evidence_id=bindings[locator])
            )
            continue
        observation = EvidenceObservation.model_validate(value, strict=False)
        if item_locator := (observation.metadata or {}).get("vql_result_locator"):
            item = resolve_source_locator_context(bundle, item_locator).value
            observation = observation.model_copy(
                update={
                    "metadata": {
                        **observation.metadata,
                        "vql_result": {
                            "presentation_id": item["result_id"],
                            "columns": item["columns"],
                            "default_columns": item["default_columns"],
                            "meaning": item["meaning"],
                            "relation": item.get("relation", {}),
                            "grain": item["grain"],
                            "availability": item["availability"],
                            "rows": item["rows"],
                            "coverage": item["coverage"],
                            "scope": item["scope"],
                            "evidence_bindings": {
                                path: bindings[path]
                                for row in item["rows"]
                                for path in row["cells"].values()
                                if path in bindings
                            },
                        },
                    }
                }
            )
        if observation.derivation:
            observation = observation.model_copy(
                update={
                    "derivation": observation.derivation.model_copy(
                        update={
                            "inputs": tuple(
                                EvidenceDerivationInput(
                                    evidence_id=bindings[operand.locator]
                                )
                                if operand.locator in bindings
                                else operand
                                for operand in observation.derivation.inputs
                            )
                        }
                    )
                }
            )
        result.append(observation)
    return result


def source_values(value, path, prefix=""):
    """Resolve a catalog path without changing the captured source."""
    if not path:
        yield prefix, value
        return
    head, _, tail = path.partition(".")
    if head == "*":
        for i, child in enumerate(value if isinstance(value, list) else []):
            yield from source_values(child, tail, f"{prefix}.{i}".strip("."))
    elif isinstance(value, dict) and head in value:
        yield from source_values(value[head], tail, f"{prefix}.{head}".strip("."))


def records(value, path, prefix=""):
    """Expand only an explicitly declared object relation."""
    for coordinate, selected in source_values(value, path, prefix):
        if isinstance(selected, list):
            for i, row in enumerate(selected):
                if isinstance(row, dict):
                    yield f"{coordinate}.{i}".strip("."), row
        elif isinstance(selected, dict):
            yield coordinate, selected


def elements(value, path):
    """Arrow UNNEST with original parent and element coordinates.

    Empty/null lists produce no elements. Duplicate values remain distinct
    source occurrences; neither a display value nor a digest identifies a row.
    """
    containers = list(source_values(value, path))
    if not containers:
        return
    arrays = pa.array([values for _, values in containers])
    if pa.types.is_null(arrays.type):
        return
    parents = pc.list_parent_indices(arrays).to_pylist()
    offsets = arrays.offsets.to_pylist()
    for position, (parent, element) in enumerate(
        zip(parents, pc.list_flatten(arrays).to_pylist(), strict=True)
    ):
        yield f"{containers[parent][0]}.{position - offsets[parent]}", element


def leaves(value, prefix=""):
    # An explicitly declared struct/list is itself a source value; maps may
    # additionally expose their declared child coordinates.
    yield prefix, value
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {
                "scope_payload",
                "query_scope",
                "scope_fingerprint",
                "source_revision",
            }:
                continue
            yield from leaves(child, f"{prefix}.{key}".strip("."))


def map_observation_locators(observation, transform):
    """Transform the complete provenance edge, including derivation operands."""
    metadata = dict(observation.metadata or {})
    for field in OBSERVATION_SOURCE_LOCATORS:
        if metadata.get(field):
            metadata[field] = transform(metadata[field])
    if "state_input_locators" in metadata:
        metadata["state_input_locators"] = [
            transform(path) for path in metadata["state_input_locators"]
        ]
    if manifest := metadata.get("vql_result"):
        metadata["vql_result"] = {
            **manifest,
            "evidence_bindings": {
                transform(path): evidence_id
                for path, evidence_id in manifest.get("evidence_bindings", {}).items()
            },
            "rows": [
                {
                    **row,
                    "cells": {
                        field: transform(path) for field, path in row["cells"].items()
                    },
                }
                for row in manifest["rows"]
            ],
        }
    updates = {
        "locator": transform(observation.locator),
        "metadata": metadata,
    }
    if observation.derivation:
        updates["derivation"] = observation.derivation.model_copy(
            update={
                "inputs": tuple(
                    i.model_copy(update={"locator": transform(i.locator)})
                    if i.locator
                    else i
                    for i in observation.derivation.inputs
                )
            }
        )
    return observation.model_copy(update=updates)


def relocate_observation(observation, prefix):
    """Relocate a domain source or coding-runtime result into its snapshot."""
    if isinstance(observation, EvidenceReference):
        return observation.model_copy(update={"locator": prefix + observation.locator})
    relocated = map_observation_locators(observation, lambda path: prefix + path)
    if not relocated.metadata.get("source_result_locator"):
        relocated.metadata["source_result_locator"] = prefix.rstrip(".")
    return relocated


def reused_columns(bundle, item_name):
    """Read archived literal types from their immutable source evidence."""
    item = bundle["items"][item_name]
    columns = dict(item["columns"])
    paths = {f: set() for f, col in columns.items() if col.get("type") == "literal"}
    if not paths:
        return columns
    for row in item["rows"]:
        for field, locator in row["cells"].items():
            if field in paths:
                paths[field].add(locator)
    datatypes = {
        record["locator"]: (record.get("literal") or {}).get("datatype")
        for record in observation_records(bundle, locators=set().union(*paths.values()))
    }
    for field, locators in paths.items():
        kinds = {datatypes.get(locator) for locator in locators} - {"null"}
        if None in kinds or len(kinds) > 1:
            continue
        resolved = literal_column(kinds.pop()) if kinds else None
        shape = columns[field]
        # The old writer overwrote only the top-level type. Preserve declared
        # alternatives, format, financial coordinates and presentation metadata.
        if "anyOf" in shape:
            alternatives = shape["anyOf"]
            if resolved is None:
                # A filtered archive may retain no non-null witnesses. Its
                # original nullable schema still names the SQL column type.
                nonnull = [b for b in alternatives if b.get("type") != "null"]
                matches = (
                    len(nonnull) == 1
                    and bool(nonnull[0].get("type"))
                    and len(nonnull) < len(alternatives)
                )
            else:
                matches = any(
                    all(branch.get(k) == v for k, v in resolved.items())
                    for branch in alternatives
                )
            if matches:
                columns[field] = {k: v for k, v in shape.items() if k != "type"}
        elif resolved is not None and not (
            shape.get("format") in {"date", "date-time"}
            and shape["format"] != resolved.get("format")
        ):
            columns[field] = {**shape, **resolved}
    return columns


def reuse_results(output, observations, resolved, bindings=None, *, schemas=None):
    """Import immutable source nodes once, without nesting previous results.

    Result manifests are views over source coordinates. Reusing a manifest
    copies that view and its source/derivation nodes, never the previous plan,
    result manifests or observation container. Capture identities coalesce the
    same source reached through different authenticated result snapshots.
    """

    source_nodes = {
        source["capture_id"]: index for index, source in enumerate(output["sources"])
    }
    selected = {}
    bindings = bindings or {}
    output_bindings = output.setdefault("evidence_bindings", {})
    for name, (bundle, item_name) in resolved.items():
        group = selected.setdefault(
            id(bundle),
            {
                "bundle": bundle,
                "items": set(),
                "bindings": dict(bundle.get("evidence_bindings", {})),
            },
        )
        group["items"].add(item_name)
        group["bindings"].update(bindings.get(name, {}))

    def add_source(source):
        identity = source["capture_id"]
        if identity not in source_nodes:
            source_nodes[identity] = len(output["sources"])
            output["sources"].append(source)
        return f"sources.{source_nodes[identity]}"

    imported = {}
    for identity, group in selected.items():
        bundle = group["bundle"]
        records = observation_records(bundle)
        by_locator = {value["locator"]: value for value in records}
        required = {
            path
            for item_name in group["items"]
            for row in bundle["items"][item_name]["rows"]
            for path in row["cells"].values()
        }
        source_paths = {
            path
            for item_name in group["items"]
            for path in bundle["items"][item_name]["source_paths"]
        }
        required.update(
            path
            for path, observation in by_locator.items()
            if observation["kind"] == "context"
            and not observation.get("literal")
            and any(path.startswith(root + ".") for root in source_paths)
        )

        def inputs(path, by_locator=by_locator):
            observation = by_locator[path]
            derivation = observation.get("derivation")
            for operand in derivation["inputs"] if derivation else ():
                if locator := operand.get("locator"):
                    yield locator
            # Nullable state inputs remain in the source snapshot even when
            # they have no numeric or literal observation to materialize.
            for locator in (observation.get("metadata") or {}).get(
                "state_input_locators", ()
            ):
                if locator in by_locator:
                    yield locator

        dependency_closure(required, inputs)
        coordinates = set(required)
        for path in required:
            metadata = by_locator[path].get("metadata") or {}
            coordinates.update(metadata_source_locators(metadata))
        source_paths.update(
            ".".join(path.split(".")[:2])
            for path in coordinates
            if path.startswith("sources.")
        )
        roots = {
            path: add_source(bundle["sources"][int(path.split(".")[1])])
            for path in sorted(source_paths, key=lambda value: int(value.split(".")[1]))
        }

        def remap(path, roots=roots):
            parts = path.split(".")
            root = ".".join(parts[:2]) if parts[0] == "sources" else parts[0]
            return roots[root] + path[len(root) :]

        for raw in records:
            if raw["locator"] not in required:
                continue
            observation = EvidenceObservation.model_validate(raw, strict=False)
            relocated = map_observation_locators(observation, remap)
            observations[relocated.locator] = relocated
            if raw["locator"] in group["bindings"]:
                output_bindings[relocated.locator] = group["bindings"][raw["locator"]]
        imported[identity] = remap, by_locator

    for name, (bundle, item_name) in resolved.items():
        identity = id(bundle)
        remap, by_locator = imported[identity]
        item = bundle["items"][item_name]
        output["items"][name] = {
            **item,
            "columns": schemas[name] if schemas is not None else item["columns"],
            "source_paths": [remap(path) for path in item["source_paths"]],
            "rows": [
                {
                    **row,
                    "cells": {
                        field: remap(path) for field, path in row["cells"].items()
                    },
                }
                for row in item["rows"]
            ],
        }
        # A reused relation keeps its existing presentation identity. Rename its
        # coordinates without serializing and hashing every displayed cell again.
        previous_root = f"items.{item_name}.result_id"
        root = by_locator[previous_root]

        def rename(path, remap=remap, item_name=item_name, name=name):
            local = f"items.{item_name}"
            return (
                f"items.{name}" + path[len(local) :]
                if path == local or path.startswith(local + ".")
                else remap(path)
            )

        observations[f"items.{name}.result_id"] = map_observation_locators(
            EvidenceObservation.model_validate(root, strict=False), rename
        )


def _prefix_observation(observation, prefix, scope, scope_hash, revision, identity_at):
    metadata = observation.metadata or {}
    owned_scope = metadata.get("scope_payload")
    if owned_scope and owned_scope != scope:
        scope = owned_scope
        scope_hash = metadata.get("scope_fingerprint") or scope_fingerprint(scope)
    relocated = relocate_observation(observation, prefix)
    scoped = relocated.model_copy(
        update={
            "source_revision": observation.source_revision or revision,
            "metadata": {
                **relocated.metadata,
                "scope_payload": scope,
                "scope_fingerprint": scope_hash,
                "source_identity": identity_at(observation.locator),
            },
        }
    )
    return (
        scoped.model_copy(update=observation_identity(scoped))
        if scoped.numeric_value is not None
        else scoped
    )


@dataclass
class CapturedSource:
    """One producer capture and its bound views for the lifetime of a read.

    Call-local result coordinates are projections of this source. Reusing it
    never executes extractors, canonicalizes values or fingerprints it again.
    """

    node: dict
    capture_id: str
    scope: dict
    scope_hash: str
    observations: dict
    identity_at: Callable[[str], str]
    relations: dict = dataclass_field(default_factory=dict)

    @classmethod
    def capture(cls, read, parameters, data, *, row_identities=None):
        data = to_jsonable_python(data)
        scope = canonical_scope_payload(data.get("query_scope") or {})
        scope_hash = scope_fingerprint(scope)
        capture_id = uuid4().hex
        revision = data.get("source_revision") or capture_id
        row_owners = (
            dict(
                zip(
                    (path for path, _ in records(data, read.rows)),
                    row_identities,
                    strict=True,
                )
            )
            if row_identities is not None
            else {}
        )

        def identity_at(locator):
            # Native records keep their primary-key identity across selections.
            # Collection metadata belongs to this immutable capture itself.
            if row_owners:
                parts = locator.split(".")
                for end in range(len(parts), 0, -1):
                    if owner := row_owners.get(".".join(parts[:end])):
                        return owner + ":" + ".".join(parts[end:])
            return f"{capture_id}:{locator}"

        extracted = [o for extractor in read.extractors for o in extractor(data)]
        coordinates = {
            o.locator: canonical_observation_locator(
                data, o.locator, derived=o.derivation is not None
            )
            for o in extracted
        }
        observations = ObservationMap()
        for observation in extracted:

            def canonical(path):
                return (
                    coordinates[path]
                    if path in coordinates
                    else canonical_observation_locator(data, path)
                )

            observation = map_observation_locators(observation, canonical)
            scoped = _prefix_observation(
                observation, "", scope, scope_hash, revision, identity_at
            )
            observations[scoped.locator] = scoped
        return cls(
            node={
                "capture_id": capture_id,
                "producer": read.producer,
                "parameters": parameters,
                "revision": revision,
                "data": data,
            },
            capture_id=capture_id,
            scope=scope,
            scope_hash=scope_hash,
            observations=observations,
            identity_at=identity_at,
        )

    def bind(self, key, read, index, observations, *, fields=None):
        relation_key = key
        if fields is not None:
            key = (*key, tuple(sorted(fields)))
            columns = {
                name: shape for name, shape in read.columns.items() if name in fields
            }
            for name in fields - columns.keys():
                for prefix, shape in read.columns.items():
                    declared = dynamic_value_schema(shape)
                    if name.startswith(prefix + ".") and declared is not None:
                        columns[name] = declared
                        break
            read = replace(read, columns=columns)
        if key not in self.relations:
            existing = next(
                (
                    item
                    for cached_key, item in self.relations.items()
                    if cached_key[: len(relation_key)] == relation_key
                    and read.columns.keys() <= item["columns"].keys()
                ),
                None,
            )
            if existing is not None:
                self.relations[key] = {
                    **existing,
                    "columns": {
                        name: existing["columns"][name] for name in read.columns
                    },
                    "rows": [
                        {
                            **row,
                            "cells": {
                                name: path
                                for name, path in row["cells"].items()
                                if name in read.columns
                            },
                        }
                        for row in existing["rows"]
                    ],
                }
        if key not in self.relations:
            self.relations[key] = _bind_relation(
                read,
                self.node["data"],
                self.scope,
                self.scope_hash,
                self.node["revision"],
                self.identity_at,
                self.observations,
            )
        item = self.relations[key]
        prefix = f"sources.{index}.data."
        required = contextual_observations(self.observations)
        required.update(path for row in item["rows"] for path in row["cells"].values())
        dependency_closure(
            required, lambda path: observation_inputs(self.observations, path)
        )
        for path, observation in self.observations.items():
            if path not in required:
                continue
            relocated = relocate_observation(observation, prefix)
            observations[relocated.locator] = relocated
        for path in tuple(self.observations.deferred):
            if path not in required:
                continue

            def materialize(path=path):
                return relocate_observation(self.observations[path], prefix)

            if isinstance(observations, ObservationMap):
                observations.deferred[prefix + path] = materialize
            else:
                observations[prefix + path] = materialize()
        return {
            **item,
            "columns": {name: dict(schema) for name, schema in item["columns"].items()},
            "source_paths": [f"sources.{index}"],
            "rows": [
                {
                    **row,
                    "cells": {
                        name: prefix + path for name, path in row["cells"].items()
                    },
                }
                for row in item["rows"]
            ],
        }


def _bind_relation(read, data, scope, scope_hash, revision, identity_at, observations):
    rows = []
    columns = dict(read.columns)
    shared_quantities = {}
    descendants = {}
    for name in columns:
        parts = name.split(".")
        for size in range(1, len(parts)):
            descendants.setdefault(".".join(parts[:size]), []).append(name)

    def include_type(field, identity):
        if field not in shared_quantities:
            shared_quantities[field] = identity
        else:
            shared_quantities[field] = {
                k: v
                for k, v in shared_quantities[field].items()
                if k in identity and identity[k] == v
            }

    public_names = {}
    for name, source_path in read.column_paths.items():
        if source_path not in public_names:
            public_names[source_path] = (
                [source_path]
                if source_path in columns and source_path not in read.column_paths
                else []
            )
        public_names[source_path].append(name)
    source_rows = (
        elements(data, read.rows) if read.element else records(data, read.rows)
    )
    for path, record in source_rows:
        # Source revision identifies the immutable capture; its locator already
        # identifies the row. Rehashing the full scope per row adds no identity.
        entity_id = f"{read.domain}:{revision}:{path}"
        cells = {}
        fields = (
            (
                [(read.element, record, *path.rsplit(".", 1))]
                if read.element in columns
                else []
            )
            if read.element
            else [
                (field, value, path, source_field)
                for source_field, value in leaves(record)
                for field in [
                    *public_names.get(source_field, (source_field,)),
                    *(
                        name
                        for name, coordinate in read.column_paths.items()
                        if value is None and coordinate.startswith(source_field + ".")
                    ),
                ]
                if field in read.columns
                or any(
                    (
                        field.startswith(name + ".")
                        and dynamic_value_schema(schema) is not None
                    )
                    or (value is None and name.startswith(field + "."))
                    for name, schema in read.columns.items()
                )
            ]
        )
        for coordinate in read.parents:
            if coordinate.name not in columns and not coordinate.key:
                continue
            field_name, parent_pattern, parent_field = (
                coordinate.name,
                coordinate.rows,
                coordinate.field,
            )
            parent_parts = parent_pattern.split(".") if parent_pattern else []
            parent_path = ".".join(path.split(".")[: len(parent_parts)])
            locator = ".".join(part for part in (parent_path, parent_field) if part)
            try:
                value = resolve_source_locator_context(data, locator).value
            except (KeyError, IndexError):
                # An absent optional parent field has no source witness.
                if coordinate.key:
                    raise
                continue
            if coordinate.key and value is None:
                raise ValueError(f"Missing parent coordinate: {field_name}")
            if field_name in columns:
                fields.append((field_name, value, parent_path, parent_field))
        for field_name, reference_field in read.column_references.items():
            if field_name not in columns:
                continue
            locator = record[reference_field]
            value = resolve_source_locator_context(data, locator).value
            owner_path, _, source_field = locator.rpartition(".")
            fields.append((field_name, value, owner_path, source_field))
        field_values = {field: value for field, value, _, _ in fields}
        # A NULL struct masks all declared children, including type coordinates.
        # Their evidence still points to the stored parent NULL, not fake paths.
        for field, value in tuple(field_values.items()):
            if value is None:
                field_values.update(dict.fromkeys(descendants.get(field, ())))
        # Scalar metadata becomes literal evidence. Financial numbers
        # are accepted only from the canonical domain extractor.
        for field, value, owner_path, source_field in fields:
            locator = f"{owner_path}.{source_field}".strip(".")
            if field not in columns and isinstance(value, (str, bool)):
                columns[field] = {
                    "type": "boolean" if isinstance(value, bool) else "string"
                }
            if (
                isinstance(observations, ObservationMap)
                and locator in observations.deferred
            ):
                origin = field_origin(
                    {
                        "relation": {
                            "domain": read.domain,
                            "view": getattr(read, "view", ""),
                        },
                        "meaning": read.meaning,
                    },
                    field,
                    columns[field],
                )

                origins = observations.additional_origins.setdefault(locator, [])
                if origin not in origins:
                    origins.append(origin)
                cells[field] = locator
                include_type(
                    field,
                    dict.fromkeys(("unit", "currency", "per_unit", "measure")),
                )
                continue
            observation = observations.get(locator)
            shape = columns.get(field, {})
            if observation is None and read.cell_extractor is not None:
                extracted = read.cell_extractor(data, record, field, locator)
                if extracted is not None:
                    observation = _prefix_observation(
                        extracted, "", scope, scope_hash, revision, identity_at
                    )
                    observations[locator] = observation
            if (
                observation is None
                and value is not None
                and any(
                    key in shape
                    for key in ("unit", "currency", "currency_field", "unit_field")
                )
            ):
                from vestry.vql.quantity_types import resolved_shape

                shape = resolved_shape(shape, field_values)
                numeric = Decimal(str(value))
                observation = EvidenceObservation(
                    source="ledger",
                    kind="observation",
                    label=column_label(field),
                    numeric_value=numeric,
                    display_value=format_currency(
                        numeric, shape["currency"], per_unit=shape.get("per_unit")
                    )
                    if shape.get("currency")
                    else f"{numeric}%"
                    if shape.get("unit") == "percent"
                    else str(numeric),
                    unit=shape.get("unit"),
                    currency=shape.get("currency"),
                    per_unit=shape.get("per_unit"),
                    measure=shape.get("measure"),
                    locator=locator,
                    source_revision=revision,
                    calculation_method="Captured typed source field",
                    metadata={
                        "scope_payload": scope,
                        "scope_fingerprint": scope_hash,
                        "source_identity": identity_at(locator),
                    },
                )
                observation = observation.model_copy(
                    update=observation_identity(observation)
                )
                observations[locator] = observation
            if observation is None and isinstance(value, (dict, list)):
                observation = EvidenceObservation(
                    source="ledger",
                    kind="observation",
                    label=source_field,
                    display_value=json.dumps(value, ensure_ascii=False),
                    locator=locator,
                    source_revision=revision,
                    structured=value,
                    metadata={
                        "scope_payload": scope,
                        "scope_fingerprint": scope_hash,
                        "source_identity": identity_at(locator),
                    },
                )
                observations[locator] = observation
            if observation is None and (
                value is None or isinstance(value, (str, bool))
            ):
                lexical = (
                    "null"
                    if value is None
                    else str(value).lower()
                    if isinstance(value, bool)
                    else value
                )
                if (
                    value is not None
                    and columns.get(field, {}).get("format") == "date-time"
                ):
                    lexical = datetime.fromisoformat(value).isoformat()
                if value is not None and isinstance(observations, ObservationMap):

                    def literal_cell(
                        locator=locator,
                        lexical=lexical,
                        field=field,
                        source_field=source_field,
                        owner_path=owner_path,
                        value=value,
                        shape=shape,
                    ):
                        return EvidenceObservation(
                            source="ledger",
                            kind="observation",
                            label=source_field,
                            display_value=lexical,
                            locator=locator,
                            source_revision=revision,
                            literal=CanonicalLiteral(
                                lexical_value=lexical,
                                datatype="boolean"
                                if isinstance(value, bool)
                                else {
                                    "date": "date",
                                    "date-time": "datetime",
                                    "uuid": "identifier",
                                }.get(shape.get("format"), "string"),
                                semantic_key=LiteralSemanticKey(
                                    field_id=source_field,
                                    entity_id=f"{read.producer}:{revision}:{owner_path}",
                                ),
                            ),
                            metadata={
                                "scope_payload": scope,
                                "scope_fingerprint": scope_hash,
                                "source_identity": identity_at(locator),
                                "field_origins": [
                                    field_origin(
                                        {
                                            "relation": {
                                                "domain": read.domain,
                                                "view": getattr(read, "view", ""),
                                            },
                                            "meaning": read.meaning,
                                        },
                                        field,
                                        shape,
                                    )
                                ],
                            },
                        )

                    observations.deferred[locator] = literal_cell
                    cells[field] = locator
                    include_type(
                        field,
                        dict.fromkeys(("unit", "currency", "per_unit", "measure")),
                    )
                    continue
                observation = EvidenceObservation(
                    source="ledger",
                    kind="observation",
                    label=source_field,
                    display_value=lexical,
                    locator=locator,
                    source_revision=revision,
                    literal=CanonicalLiteral(
                        lexical_value=lexical,
                        datatype="null"
                        if value is None
                        else "boolean"
                        if isinstance(value, bool)
                        else {
                            "date": "date",
                            "date-time": "datetime",
                            "uuid": "identifier",
                        }.get(columns.get(field, {}).get("format"), "string"),
                        semantic_key=LiteralSemanticKey(
                            field_id=source_field,
                            entity_id=f"{read.producer}:{revision}:{owner_path}",
                        ),
                    ),
                    metadata={
                        "scope_payload": scope,
                        "scope_fingerprint": scope_hash,
                        "source_identity": identity_at(locator),
                    },
                )
                observations[locator] = observation
            if observation is None:
                continue
            origin = field_origin(
                {
                    "relation": {
                        "domain": read.domain,
                        "view": getattr(read, "view", ""),
                    },
                    "meaning": read.meaning,
                },
                field,
                shape,
            )
            origins = list(observation.metadata.get("field_origins", ()))
            if origin not in origins:
                origins.append(origin)
            observation = observation.model_copy(
                update={"metadata": {**observation.metadata, "field_origins": origins}}
            )
            observations[locator] = observation
            if value is None:
                from vestry.vql.quantity_types import resolved_shape

                # A null struct makes its selected descendants null. All point
                # to the actual parent field, never to an invented child path.
                selected_fields = descendants.get(field, [])
                if field in columns or not selected_fields:
                    selected_fields = [field, *selected_fields]
                for name in selected_fields:
                    cells[name] = locator
                    columns.setdefault(name, {"type": "null", "nullable": True})
                    shape = resolved_shape(columns[name], field_values)
                    include_type(
                        name,
                        {
                            key: shape[key]
                            for key in ("unit", "currency", "per_unit", "measure")
                            if key in shape
                        },
                    )
                continue
            cells[field] = locator
            if observation.numeric_value is not None:
                columns[field] = {**columns.get(field, {}), "type": "quantity"}
            elif observation.structured is not None:
                columns[field] = {
                    **columns.get(field, {}),
                    "type": "object"
                    if isinstance(observation.structured, dict)
                    else "array",
                }
            include_type(
                field,
                {
                    "unit": observation.unit,
                    "currency": observation.currency,
                    "per_unit": observation.per_unit,
                    "measure": observation.measure,
                },
            )
        rows.append(
            {
                "key": entity_id,
                "cells": cells,
            }
        )
    for field, shared in shared_quantities.items():
        shape = columns[field] = dict(columns[field])
        for key, value in shared.items():
            # A known value specializes, rather than replaces, its coordinate.
            shape[key] = value
    availability = data.get("availability", "available")
    if isinstance(availability, dict):
        availability = availability["state"]
    if not rows:
        # Empty relations retain a discoverable shape, never fake values.
        columns = {name: dict(schema) for name, schema in read.columns.items()}
    return {
        "result_id": uuid4().hex,
        "rows": rows,
        "columns": columns,
        "default_columns": [c for c in read.default_columns if c in columns]
        or list(columns),
        "grain": read.grain,
        "meaning": read.meaning,
        "relation": {"domain": read.domain, "view": getattr(read, "view", "")},
        "availability": availability,
        "coverage": "partial" if data.get("has_more") else "complete",
        "scope": scope,
    }


def seal_result(output, observations):
    # Intermediate relations belong to execution. A result owns its requested
    # outputs and their full dependency closure; exporting the entire working
    # graph forces every downstream transport to copy unused observations.
    items = output["items"] = {
        name: output["items"][name] for name in output["outputs"]
    }
    if "derived" in output or "derived_scopes" in output:
        calculation_id = output.setdefault("calculation_id", uuid4().hex)
        for path, observation in observations.items():
            if path.startswith(("derived.", "derived_scopes.")):
                observations[path] = observation.model_copy(
                    update={
                        "metadata": {
                            **(observation.metadata or {}),
                            "source_identity": (
                                f"vql-calculation:{calculation_id}:{path}"
                            ),
                        }
                    }
                )
    for name, item in items.items():
        item.setdefault("default_columns", list(item["columns"]))
        item["columns"] = {
            field: {"label": column_label(field), **schema}
            for field, schema in item["columns"].items()
        }
        root = f"items.{name}.result_id"
        presentation_id = (
            observations[root].source_revision
            if root in observations
            else item.get("result_id") or uuid4().hex
        )
        item["result_id"] = presentation_id
        item["row_count"] = len(item["rows"])
        observations[root] = EvidenceObservation(
            source="ledger",
            kind="context",
            label=f"{name} result",
            display_value=presentation_id,
            locator=root,
            source_revision=presentation_id,
            literal=CanonicalLiteral(
                lexical_value=presentation_id,
                datatype="identifier",
                semantic_key=LiteralSemanticKey(
                    field_id="result_id", entity_id=f"vql-result:{presentation_id}"
                ),
            ),
            metadata={
                "source_identity": f"vql-result:{presentation_id}",
                "vql_result_locator": f"items.{name}",
            },
        )
        count_locator = f"items.{name}.row_count"
        observations[count_locator] = EvidenceObservation(
            source="ledger",
            kind="metric",
            label=f"{name} returned rows",
            **_count_value(item["row_count"]),
            unit="count",
            measure="returned_records",
            entity_scope=f"vql-result:{presentation_id}",
            aggregation="count_returned_rows",
            locator=count_locator,
            source_revision=presentation_id,
            metadata={
                "source_identity": f"vql-result:{presentation_id}:row_count",
                "count_source_locator": f"items.{name}.rows",
                "count_source_identity": "key",
                **(
                    {"counted_relation": item["relation"]} if "relation" in item else {}
                ),
                "grain": item["grain"],
                "meaning": item["meaning"],
                "coverage": item["coverage"],
                "scope_payload": item["scope"],
            },
        )
    if published := (output.get("plan") or {}).get("publish"):
        refs = []
        for name in published:
            item = items[name]
            cell = observations[item["rows"][0]["cells"]["value"]]
            if cell.numeric_value is None:
                refs.clear()
                break
            refs.append(field_reference(item["result_id"], 0, "value"))
        # One receipt owns the entire selection, including an unavailable result.
        root = observations[f"items.{next(iter(published))}.result_id"]
        root.metadata["published_fields"] = refs
    required = {f"items.{name}.result_id" for name in items}
    # Frontier and availability remain proof inputs even for an empty result.
    required.update(contextual_observations(observations))
    for item in items.values():
        for row in item["rows"]:
            required.update(row["cells"].values())

    dependency_closure(required, lambda path: observation_inputs(observations, path))
    # Canonical coordinate order is independent of cache hits and the order in
    # which deferred cells were inspected. Only this closure becomes objects.
    selected = {path: observations[path] for path in sorted(required)}
    _capture_calculations(output, selected)
    scope_pool = ScopePool()
    output["observations"] = []
    for observation in selected.values():
        record = observation.model_dump(mode="json", exclude_none=True)
        metadata = record.get("metadata", {})
        if isinstance(metadata.get("scope_payload"), dict):
            metadata["scope_payload"] = scope_pool.intern(metadata["scope_payload"])
        output["observations"].append(record)
    if "evidence_bindings" in output:
        output["evidence_bindings"] = {
            path: identity
            for path, identity in output["evidence_bindings"].items()
            if path in required
        }
    output["observations"] = pack_observations(output["observations"])
    return output


def _capture_calculations(output, observations):
    """Seal each calculation as the same immutable source node used by reads.

    Execution buffers do not belong in published bundles. Source ownership is
    per named expression, so reusing one result cannot import unrelated outputs.
    The ordinary shared-source storage then persists each computation once.
    """
    records = {key: output.pop(key, {}) for key in ("derived", "derived_scopes")}
    coordinates = set(observations)
    coordinates.update(
        path
        for observation in observations.values()
        for path in metadata_source_locators(observation.metadata or {})
    )
    names = {
        path.split(".")[1]
        for path in coordinates
        if path.startswith(("derived.", "derived_scopes."))
    }
    if not names:
        return
    roots = {}
    for name in sorted(names):
        identity = f"{output['calculation_id']}:{name}"
        root = f"sources.{len(output['sources'])}.data"
        output["sources"].append(
            {
                "capture_id": identity,
                "producer": "vql.expression",
                "revision": identity,
                "parameters": {"name": name},
                "data": {
                    key: value[name] for key, value in records.items() if name in value
                },
            }
        )
        for key in records:
            roots[f"{key}.{name}"] = f"{root}.{key}"

    def relocate(path):
        if path.startswith(("derived.", "derived_scopes.")):
            parts = path.split(".", 2)
            return roots[".".join(parts[:2])] + (
                "." + parts[2] if len(parts) == 3 else ""
            )
        return path

    for item in output["items"].values():
        for row in item["rows"]:
            row["cells"] = {
                field: relocate(path) for field, path in row["cells"].items()
            }
        item["source_paths"] = list(
            dict.fromkeys(
                [
                    *item["source_paths"],
                    *(
                        ".".join(path.split(".")[:2])
                        for row in item["rows"]
                        for path in row["cells"].values()
                    ),
                ]
            )
        )
    for path, observation in list(observations.items()):
        if (
            not path.startswith(("derived.", "derived_scopes."))
            and not observation.derivation
            and not any(
                path.startswith(("derived.", "derived_scopes."))
                for path in metadata_source_locators(observation.metadata or {})
            )
        ):
            continue
        del observations[path]
        mapped = map_observation_locators(observation, relocate)
        observations[mapped.locator] = mapped
    if "evidence_bindings" in output:
        output["evidence_bindings"] = {
            relocate(path): identity
            for path, identity in output["evidence_bindings"].items()
        }


def scalar_value(observation):
    """One transport value representation for code and model inspection."""
    if observation.get("numeric_value") is not None:
        return observation["numeric_value"]
    if observation.get("structured") is not None:
        return observation["structured"]
    literal = observation.get("literal")
    if not literal:
        return observation["display_value"]
    if literal["datatype"] == "null":
        return None
    if literal["datatype"] == "boolean":
        return literal["lexical_value"] == "true"
    return literal["lexical_value"]


def runtime_rows(item, observations, *, columns=None):
    """Materialize only the rows and fields consumed by the caller."""
    return [
        {
            field: scalar_value(observations[locator])
            for field, locator in row["cells"].items()
            if columns is None or field in columns
        }
        for row in item["rows"]
    ]


def _count_value(count):
    return {"numeric_value": Decimal(count), "display_value": str(count)}


def result_cell(observation, reference):
    """Serialize one source-owned value for any result position."""
    numeric = observation.get("numeric_value") is not None
    return {
        "ref": reference,
        "value": to_jsonable_python(scalar_value(observation)),
        "answer_token": value_anchor(reference, observation["display_value"] or None),
        "datatype": (
            "decimal"
            if numeric
            else "json"
            if observation.get("structured") is not None
            else observation["literal"]["datatype"]
            if observation.get("literal")
            else "string"
        ),
    }


def result_cells(item, observations, references, columns):
    """Complete code-readable cells; display defaults do not limit query data."""
    rows = []
    for row in item["rows"]:
        cells = {
            field: result_cell(observations[path], references[path])
            if (path := row["cells"].get(field)) is not None
            else {"ref": None, "value": None, "datatype": "missing"}
            for field in columns
        }
        rows.append(cells)
    scope = ScopeProjector(item["scope"])
    origins = {
        field: field_origin(item, field, column) for field, column in columns.items()
    }
    context = factor_context(
        columns,
        [
            {
                field: observation_context(
                    observations[path], columns[field], scope, origin=origins[field]
                )
                for field, path in row["cells"].items()
            }
            for row in item["rows"]
        ],
    )
    return {
        "rows": rows,
        **context,
    }


@dataclass(frozen=True)
class PublishedResult:
    """One published object; consumers select a projection without republishing."""

    bundle: dict
    references: dict
    proof_refs: tuple

    @cached_property
    def result(self):
        return result_manifest(self.bundle, self.references)

    def preview(self, row_limit):
        if all(
            len(self.bundle["items"][name]["rows"]) <= row_limit
            for name in self.bundle["outputs"]
        ):
            return self.result
        return result_manifest(self.bundle, self.references, row_limit=row_limit)

    @cached_property
    def receipt(self):
        from vestry.vql.activity import project_result_activity

        return {
            "result": project_result_activity(self.preview(0)),
            "proof_refs": list(self.proof_refs),
        }


def result_manifest(bundle, references, *, row_limit=None):
    """Project visible rows while preserving the full count, identity and scope."""
    rows = {
        name: (
            bundle["items"][name]["rows"]
            if row_limit is None
            else bundle["items"][name]["rows"][:row_limit]
        )
        for name in bundle["outputs"]
    }
    required = {
        path
        for visible in rows.values()
        for row in visible
        for path in row["cells"].values()
    }
    observations = (
        {o["locator"]: o for o in observation_records(bundle, locators=required)}
        if required
        else {}
    )
    items = {}
    for name in bundle["outputs"]:
        item = bundle["items"][name]
        receipt = {
            key: item[key]
            for key in (
                "result_id",
                "default_columns",
                "grain",
                "meaning",
                "availability",
                "coverage",
            )
        }
        receipt["scope"] = ScopeProjector(item["scope"]).base
        receipt["relation"] = item.get("relation", {})
        receipt["columns"] = {
            field: dict(schema) for field, schema in item["columns"].items()
        }
        receipt["ref"] = references[f"items.{name}.result_id"]
        receipt["answer_token"] = result_anchor(receipt["ref"])
        count_path = f"items.{name}.row_count"
        receipt["row_count"] = {
            **result_cell(_count_value(item["row_count"]), references[count_path]),
            "unit": "count",
        }
        visible = rows[name]
        if len(visible) < len(item["rows"]):
            receipt["rows_previewed"] = len(visible)
        receipt.update(
            result_cells(
                {**item, "rows": visible}, observations, references, receipt["columns"]
            )
        )
        if item["scope"].get("scope_kind") == "named_metric" and receipt["rows"]:
            value = receipt["rows"][0]["value"]
            if value["datatype"] == "decimal":
                receipt["fact_token"] = fact_anchor(
                    field_reference(item["result_id"], 0, "value")
                )
        items[name] = receipt
    return {
        "protocol": "vql/1",
        **({"committed": bundle["committed"]} if "committed" in bundle else {}),
        "items": items,
    }
