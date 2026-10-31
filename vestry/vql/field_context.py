"""Shared field metadata for code and model results, with lossless factoring.

Metadata is owned at table, column, row and exceptional cell granularity. These
are disjoint parts of the same field context, not inherited query assumptions.
The complete source graph remains in evidence storage.
"""

from vestry.attribution.semantic_context import quantity_context


def _take_common(cells):
    if len(cells) < 2:
        return {}
    shared = {
        key: value
        for key, value in cells[0].items()
        if all(key in cell and cell[key] == value for cell in cells[1:])
    }
    for cell in cells:
        for key in shared:
            del cell[key]
    return shared


def _factor_row(row):
    properties = {}
    for field, cell in row.items():
        if cell.get("state") == "unavailable":
            continue
        for key, value in cell.items():
            groups = properties.setdefault(key, [])
            match = next((group for group in groups if group[0] == value), None)
            if match is None:
                groups.append((value, [field]))
            else:
                match[1].append(field)
    shared = {}
    for key, groups in properties.items():
        for value, fields in groups:
            if len(fields) < 2:
                continue
            shared.setdefault(tuple(fields), {})[key] = value
            for field in fields:
                del row[field][key]
    return [
        {"columns": list(fields), "metadata": metadata}
        for fields, metadata in shared.items()
    ]


def project_scope(scope):
    """Expose semantic selection, without row identity lists or proof digests."""
    if isinstance(scope, dict):
        return {
            key: project_scope(value)
            for key, value in scope.items()
            if key not in {"member_keys", "scope_fingerprint", "query_fingerprint"}
        }
    if isinstance(scope, list):
        return [project_scope(value) for value in scope]
    return scope


# Evidence storage owns proof payloads and their addresses. Semantic consumers
# retain every business attribute, including goal/statement/schedule context,
# rather than maintaining their own incomplete financial-field allowlists.
_PROOF_METADATA_KEYS = frozenset(
    {
        "scope_fingerprint",
        "query_scope_fingerprint",
        "source_identity",
        "source_record_key",
        "source_result_locator",
        "source_currency_locator",
        "source_scope_locator",
        "count_source_locator",
        "count_source_identity",
        "producer_locator",
        "producer_source_record_key",
        "producer_source_revision",
        "raw_fields",
        "raw_fields_binding",
        "authoring_record",
        "vql_result",
    }
)


def semantic_metadata(metadata):
    """Project meaning from captured evidence without copying proof storage."""
    return project_scope(
        {
            key: value
            for key, value in metadata.items()
            if key not in _PROOF_METADATA_KEYS
        }
    )


class ScopeProjector:
    """Project each owned scope once per relation, not once per scalar cell."""

    def __init__(self, result_scope):
        self.base = project_scope(result_scope)
        self.scopes = {}

    def __call__(self, metadata):
        metadata = metadata or {}
        scope = metadata.get("scope_payload")
        if scope is None:
            return {}
        identity = metadata.get("scope_fingerprint") or id(scope)
        if identity not in self.scopes:
            self.scopes[identity] = project_scope(scope)
        owned = self.scopes[identity]
        return {"scope": owned} if owned != self.base else {}


def field_origin(relation, field, column):
    """The relation and field declaration jointly own this source definition."""
    return {
        **relation.get("relation", {}),
        "field": field,
        "meaning": relation["meaning"],
        **({"definition": column["description"]} if column.get("description") else {}),
    }


def observation_context(observation, column, scope_projector, *, origin):
    """Carry producer-owned meaning alongside a scalar runtime value.

    Column declarations already own shared units. Field context carries only
    differences and source definitions; no evidence is reconstructed or hashed.
    """
    metadata = observation.get("metadata") or {}
    context = {
        "kind": observation["kind"],
        **scope_projector(metadata),
        **quantity_context(metadata),
    }
    if "field_origins" in context:
        sources = [source for source in context["field_origins"] if source != origin]
        if sources:
            context["field_origins"] = sources
        else:
            del context["field_origins"]
    for field in (
        "unit",
        "currency",
        "per_unit",
        "measure",
        "temporal_scope",
        "entity_scope",
        "aggregation",
        "scenario_id",
    ):
        value = observation.get(field)
        if value is not None and value != column.get(field):
            context[field] = value
    if observation.get("numeric_value") is not None:
        context["semantic_role"] = observation["semantic_role"]
    definition = observation.get("calculation_method") or metadata.get(
        "calculation_method"
    )
    if definition:
        context["definition"] = definition
    for field in (
        "selection_kind",
        "member_count",
        "contributing_count",
        "operand_count",
        "is_partial",
    ):
        if field in metadata:
            context[field] = metadata[field]
    return context


def factor_context(columns, rows):
    """Share complete semantic attributes, retaining each scope as one record.

    A scope or business definition stays intact instead of making consumers
    assemble its members from unrelated fragments. Absence, null and empty
    objects remain distinct; the source-owned records are never mutated.
    """
    rows = [{field: dict(cell) for field, cell in row.items()} for row in rows]
    populated = [
        cell
        for row in rows
        for cell in row.values()
        if cell.get("state") != "unavailable"
    ]
    evidence = _take_common(populated) if len(columns) > 1 else {}
    for field in columns:
        cells = [
            row[field]
            for row in rows
            if field in row and row[field].get("state") != "unavailable"
        ]
        if shared := _take_common(cells):
            columns[field]["evidence"] = shared
    row_evidence = [_factor_row(row) for row in rows]
    cell_evidence = [
        {field: cell for field, cell in row.items() if cell} for row in rows
    ]
    return {
        **({"evidence": evidence} if evidence else {}),
        **({"row_evidence": row_evidence} if any(row_evidence) else {}),
        **({"cell_evidence": cell_evidence} if any(cell_evidence) else {}),
    }
