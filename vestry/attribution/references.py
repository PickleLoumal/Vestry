"""Deterministic run-local references for model-facing evidence selection."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from vestry.attribution.anchors import VALUE_LINK_RE, value_anchor
from vestry.attribution.contracts import (
    AUTHORING_RECORD_METADATA_KEY,
    AttributionRunSnapshot,
    EvidenceHandle,
    EvidenceItem,
)
from vestry.attribution.formula_semantics import map_expression_variables

MODEL_EVIDENCE_REFERENCE_RE = re.compile(r"^v[1-9][0-9]*$")
MODEL_EVIDENCE_MARKER_RE = re.compile(
    r"\[(?P<kind>value|cite|citation):(?P<refs>v[1-9][0-9]*(?:\s*,\s*v[1-9][0-9]*)*)\]"
)
_REFERENCE_FIELDS = frozenset(
    {"ref", "refs", "model_ref", "formula_ref", "evidence_ref"}
)
_REFERENCE_MARKER_FIELDS = frozenset({"value_marker", "citation_marker"})


def model_references_in(value: Any, *, field: str = "") -> frozenset[str]:
    """Selection and replay traverse the same reference-bearing syntax."""
    found: set[str] = set()

    def collect(reference: str) -> str:
        found.add(reference)
        return reference

    _map_model_references(value, collect, field=field)
    return frozenset(found)


def rebind_model_references(
    value: Any, references: Mapping[str, str], *, field: str = ""
) -> Any:
    """Reproject run-local refs using an explicit canonical identity mapping.

    Unknown refs fail closed so a historical v1 can never silently select the
    current run's unrelated v1. Ordinary prose and numbers are unchanged.
    """

    return _map_model_references(value, references.__getitem__, field=field)


def _map_model_references(
    value: Any,
    replace: Callable[[str], str],
    *,
    field: str = "",
    local_names: Mapping[str, str] | None = None,
    structured_only: bool = False,
) -> Any:
    if field == "tool_output":
        # Tool envelopes own typed evidence cells. Retrieved text inside them
        # belongs to the source document, which can contain another run's vN.
        if isinstance(value, str):
            try:
                decoded = json.loads(value)
            except json.JSONDecodeError:
                return value
            return json.dumps(
                _map_model_references(decoded, replace, structured_only=True),
                ensure_ascii=False,
            )
        return _map_model_references(value, replace, structured_only=True)
    if isinstance(value, Mapping):
        recipe = value.get("results", value)
        if isinstance(value.get("cmd"), str):
            # A shell program is opaque code. Keep its variable/file names and
            # rebind sources through the existing named-input contract instead
            # of substituting identifiers inside scripts or heredocs.
            inputs = [
                {"name": item, "selection": "value", "evidence_ref": item}
                if isinstance(item, str) and MODEL_EVIDENCE_REFERENCE_RE.fullmatch(item)
                else item
                for item in value.get("inputs", [])
            ]
            bound_names = {
                item["name"]
                for item in inputs
                if isinstance(item, Mapping) and isinstance(item.get("name"), str)
            }
            if isinstance(recipe, Mapping) and "values" in recipe:
                for reference in sorted(
                    model_references_in({"values": recipe["values"]})
                ):
                    if reference not in bound_names:
                        inputs.append(
                            {
                                "name": reference,
                                "selection": "value",
                                "evidence_ref": reference,
                            }
                        )
                        bound_names.add(reference)
            value = {**value, "inputs": inputs}
        if local_names is None and isinstance(recipe, Mapping):
            values = recipe.get("values", [] if "cmd" in value else None)
            if isinstance(values, (list, tuple)):
                # Batch keys and explicit file aliases are lexical locals, not
                # run refs. Alpha-rename vN-shaped locals so remapping a source
                # into that ordinal cannot capture a different operand.
                names = {
                    item["key"]
                    for item in values
                    if isinstance(item, Mapping) and isinstance(item.get("key"), str)
                }
                inputs = value.get("inputs", [])
                names.update(
                    item["name"]
                    for item in inputs
                    if isinstance(item, Mapping) and isinstance(item.get("name"), str)
                )
                names.difference_update(
                    item for item in inputs if isinstance(item, str)
                )
                local_names = {name: name for name in names}
                for name in sorted(names):
                    if "cmd" not in value and MODEL_EVIDENCE_REFERENCE_RE.fullmatch(
                        name
                    ):
                        renamed = "local_" + name
                        while renamed in names:
                            renamed += "_"
                        names.add(renamed)
                        local_names[name] = renamed
        return {
            key: _map_model_references(
                item,
                replace,
                field=(
                    "tool_output"
                    if key == "output" and value.get("type") == "function_call_output"
                    else "operand"
                    if key == "name" and field == "inputs"
                    else "definition"
                    if key == "key" and field == "values"
                    else key
                ),
                local_names=local_names,
                structured_only=structured_only,
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [
            _map_model_references(
                item,
                replace,
                field=field,
                local_names=local_names,
                structured_only=structured_only,
            )
            for item in value
        ]
    if not isinstance(value, str):
        return value
    if structured_only and field not in _REFERENCE_FIELDS | _REFERENCE_MARKER_FIELDS:
        return value
    if field == "cmd":
        return value
    if field in _REFERENCE_FIELDS and MODEL_EVIDENCE_REFERENCE_RE.fullmatch(value):
        return replace(value)
    if field == "definition":
        return (local_names or {}).get(value, value)

    def operand(name: str) -> str:
        if local_names is not None and name in local_names:
            return local_names[name]
        return replace(name) if MODEL_EVIDENCE_REFERENCE_RE.fullmatch(name) else name

    if field in {"inputs", "operand"}:
        return operand(value)
    if field == "expression":
        return map_expression_variables(value, operand)
    if value.lstrip().startswith(("{", "[")):
        try:
            decoded = json.loads(value)
        except ValueError:
            pass
        else:
            return json.dumps(
                _map_model_references(decoded, replace, local_names=local_names),
                ensure_ascii=False,
            )
    value = VALUE_LINK_RE.sub(
        lambda match: (
            f"[{match.group('label')}](value:{replace(match.group('reference'))})"
        ),
        value,
    )
    return MODEL_EVIDENCE_MARKER_RE.sub(
        lambda match: "["
        + match.group("kind")
        + ":"
        + ",".join(replace(ref.strip()) for ref in match.group("refs").split(","))
        + "]",
        value,
    )


def model_evidence_cell(reference: str, item: Mapping[str, Any]) -> dict[str, str]:
    """One authoring interface for a canonical value or source observation.

    A citation selects evidence; a value marker selects the producer-owned
    display and typed value. Tool views share this authoring contract.
    """

    if MODEL_EVIDENCE_REFERENCE_RE.fullmatch(reference) is None:
        raise ValueError("Evidence projection requires a current model reference")
    cell = {
        "ref": reference,
        "value": str(item.get("display_value") or ""),
        "citation_marker": f"[cite:{reference}]",
    }
    if item.get("label"):
        cell["label"] = str(item["label"])
    metadata = item.get("metadata")
    if isinstance(metadata, Mapping):
        if metadata.get("calculation_method"):
            cell["definition"] = str(metadata["calculation_method"])
        for field in (
            "statement_id",
            "closing_date",
            "cycle_start_date",
            "due_date",
            "payment_date",
            "proposal_revision_id",
            "proposal_status",
            "cycle_state",
            "obligation_state",
            "reminder_state",
            "payment_kind",
            "cycle_state_before",
            "obligation_state_before",
            "action",
        ):
            if metadata.get(field) is not None:
                cell[field] = str(metadata[field])
    quantity = item.get("quantity")
    literal = item.get("literal")
    if isinstance(quantity, Mapping) or (
        item.get("kind") != "quote" and isinstance(literal, Mapping)
    ):
        # The model selects identity; the renderer owns the exact source value.
        if isinstance(quantity, Mapping):
            cell.pop("citation_marker")
        else:
            # Literal values also support authored interpretations (translated
            # labels, status descriptions). Keep their source-citation operation;
            # a value anchor still requires the exact typed field, never a guess.
            cell["datatype"] = str(literal["datatype"])
        # Financial quantities select the canonical display through [value:ref].
        # Do not also advertise a second copy-and-edit Markdown representation.
        if not isinstance(quantity, Mapping):
            cell["value_marker"] = (
                value_anchor(reference)
                if "\n" in cell["value"] or "\r" in cell["value"]
                else value_anchor(reference, cell.pop("value"))
            )
    if isinstance(quantity, Mapping):
        # Formulas select this identity; the host resolves its exact Decimal.
        # The model only needs the display and scope, not a second numeric copy.
        for source, target in (
            ("dimension", "dimension"),
            ("canonical_unit", "unit"),
            ("per_unit", "per_unit"),
            ("measure", "measure"),
            ("aggregation", "aggregation"),
            ("temporal_scope", "temporal_scope"),
            ("entity_scope", "entity_scope"),
            ("semantic_role", "semantic_role"),
            ("scenario_id", "scenario_id"),
        ):
            value = quantity.get(source)
            if value is not None:
                cell[target] = str(value)
        metadata = item.get("metadata")
        if (
            isinstance(metadata, Mapping) and metadata.get("source_text_locator")
        ) or item.get("source_text_locator"):
            # Literal text retains its original quantity; unknown units are
            # exposed only in the model view, never as measured dimensionless data.
            if quantity.get("dimension") == "scalar":
                cell["dimension"] = "unspecified"
                cell["unit"] = "unspecified"
            if quantity.get("per_unit") is None:
                cell["per_unit"] = "unspecified_in_literal_text"
        if isinstance(metadata, Mapping) and metadata.get("ledger_id"):
            cell["ledger_id"] = str(metadata["ledger_id"])
        if isinstance(metadata, Mapping):
            if metadata.get("analysis_value_kind"):
                cell["analysis_value_kind"] = str(metadata["analysis_value_kind"])
            for field in (
                "is_partial",
                "period_state",
                "value_kind",
                "exclude_from_ei",
                "respect_ei_exclusion",
            ):
                if metadata.get(field) is not None:
                    cell[field] = (
                        str(metadata[field]).lower()
                        if isinstance(metadata[field], bool)
                        else str(metadata[field])
                    )
    return cell


@dataclass(frozen=True, slots=True)
class EvidenceRecordField:
    """One canonical child value in a producer-declared authoring record."""

    field_id: str
    field_label: str
    field_order: int
    evidence: EvidenceItem
    handle: EvidenceHandle


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    """A run-local selection unit whose children remain canonical evidence."""

    schema_id: str
    record_id: str
    origin_call_id: str
    collection_id: str | None
    collection_label: str | None
    fields: tuple[EvidenceRecordField, ...]

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(field.evidence.evidence_id for field in self.fields)


def _nonempty_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _required_field_ids(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, (list, tuple)):
        return None
    field_ids = tuple(
        field_id for item in value if (field_id := _nonempty_string(item)) is not None
    )
    if not field_ids or len(field_ids) != len(value):
        return None
    if len(set(field_ids)) != len(field_ids):
        return None
    return field_ids


@dataclass(frozen=True, slots=True)
class EvidenceRecordIndex:
    """Validated producer records derived entirely from canonical metadata."""

    records: tuple[EvidenceRecord, ...]

    @classmethod
    def from_snapshot(
        cls,
        snapshot: AttributionRunSnapshot,
    ) -> EvidenceRecordIndex:
        evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
        grouped: dict[
            tuple[str, str, str],
            list[tuple[EvidenceItem, EvidenceHandle, Mapping[str, Any]]],
        ] = {}
        group_order: list[tuple[str, str, str]] = []
        invalid_groups: set[tuple[str, str, str]] = set()
        required_by_group: dict[tuple[str, str, str], tuple[str, ...]] = {}

        for handle in snapshot.handles:
            evidence = evidence_by_id.get(handle.evidence_id)
            if evidence is None:
                continue
            raw_record = evidence.metadata.get(AUTHORING_RECORD_METADATA_KEY)
            if not isinstance(raw_record, Mapping):
                continue
            schema_id = _nonempty_string(raw_record.get("schema_id"))
            record_id = _nonempty_string(raw_record.get("record_id"))
            field_id = _nonempty_string(raw_record.get("field_id"))
            field_label = _nonempty_string(raw_record.get("field_label"))
            field_order = raw_record.get("field_order")
            required_field_ids = _required_field_ids(
                raw_record.get("required_field_ids")
            )
            if (
                schema_id is None
                or record_id is None
                or field_id is None
                or field_label is None
                or not isinstance(field_order, int)
                or isinstance(field_order, bool)
                or field_order < 0
                or required_field_ids is None
                or (evidence.quantity is None and evidence.literal is None)
            ):
                continue
            group_key = (evidence.origin_call_id, schema_id, record_id)
            if group_key not in grouped:
                grouped[group_key] = []
                group_order.append(group_key)
                required_by_group[group_key] = required_field_ids
            elif required_by_group[group_key] != required_field_ids:
                invalid_groups.add(group_key)
            grouped[group_key].append((evidence, handle, raw_record))

        records: list[EvidenceRecord] = []
        for group_key in group_order:
            if group_key in invalid_groups:
                continue
            required_field_ids = required_by_group[group_key]
            candidates = grouped[group_key]
            fields_by_id: dict[str, EvidenceRecordField] = {}
            collection_ids: set[str | None] = set()
            collection_labels: set[str | None] = set()
            malformed = False
            for evidence, handle, raw_record in candidates:
                field_id = str(raw_record["field_id"]).strip()
                field_label = str(raw_record["field_label"]).strip()
                field_order = int(raw_record["field_order"])
                if (
                    field_id in fields_by_id
                    or field_id not in required_field_ids
                    or field_order != required_field_ids.index(field_id)
                ):
                    malformed = True
                    break
                fields_by_id[field_id] = EvidenceRecordField(
                    field_id=field_id,
                    field_label=field_label,
                    field_order=field_order,
                    evidence=evidence,
                    handle=handle,
                )
                collection_ids.add(_nonempty_string(raw_record.get("collection_id")))
                collection_labels.add(
                    _nonempty_string(raw_record.get("collection_label"))
                )
            if malformed or set(fields_by_id) != set(required_field_ids):
                continue
            if len(collection_ids) > 1 or len(collection_labels) > 1:
                continue
            fields = tuple(fields_by_id[field_id] for field_id in required_field_ids)
            record = EvidenceRecord(
                schema_id=group_key[1],
                record_id=group_key[2],
                origin_call_id=group_key[0],
                collection_id=next(iter(collection_ids), None),
                collection_label=next(iter(collection_labels), None),
                fields=fields,
            )
            records.append(record)
        return cls(records=tuple(records))

    @property
    def grouped_evidence_ids(self) -> frozenset[str]:
        return frozenset(
            field.evidence.evidence_id
            for record in self.records
            for field in record.fields
        )


@dataclass(frozen=True, slots=True)
class ModelEvidenceReferenceIndex:
    """A derived view over one immutable attribution snapshot.

    ``vN`` is never persisted as evidence identity. The canonical evidence ID
    and full handle remain server-owned; this index only makes the snapshot's
    stable handle order cheap for a model to select.
    """

    evidence_by_reference: dict[str, EvidenceItem]
    handle_by_reference: dict[str, EvidenceHandle]
    reference_by_evidence_id: dict[str, str]
    evidence_by_id: dict[str, EvidenceItem]

    @classmethod
    def from_snapshot(
        cls,
        snapshot: AttributionRunSnapshot,
    ) -> ModelEvidenceReferenceIndex:
        evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
        evidence_by_reference: dict[str, EvidenceItem] = {}
        handle_by_reference: dict[str, EvidenceHandle] = {}
        reference_by_evidence_id: dict[str, str] = {}
        ordinal = 0
        for handle in snapshot.handles:
            evidence = evidence_by_id.get(handle.evidence_id)
            if evidence is None:
                continue
            ordinal += 1
            reference = f"v{ordinal}"
            evidence_by_reference[reference] = evidence
            handle_by_reference[reference] = handle
            reference_by_evidence_id[handle.evidence_id] = reference
        return cls(
            evidence_by_reference=evidence_by_reference,
            handle_by_reference=handle_by_reference,
            reference_by_evidence_id=reference_by_evidence_id,
            evidence_by_id=evidence_by_id,
        )

    def reference_for_evidence_id(self, evidence_id: str) -> str | None:
        return self.reference_by_evidence_id.get(evidence_id)

    def evidence_for_reference(self, reference: str) -> EvidenceItem | None:
        return self.evidence_by_reference.get(reference)

    def handle_for_reference(self, reference: str) -> EvidenceHandle | None:
        return self.handle_by_reference.get(reference)

    def handle_for_authoring_reference(
        self,
        reference: str,
    ) -> EvidenceHandle | None:
        """Resolve only the public run-local ``vN`` authoring interface."""

        return self.handle_by_reference.get(reference.strip())

    def evidence_for_authoring_reference(
        self,
        reference: str,
    ) -> EvidenceItem | None:
        handle = self.handle_for_authoring_reference(reference)
        if handle is None:
            return None
        return self.evidence_by_id.get(handle.evidence_id)

    def canonical_alias_for_authoring_reference(
        self,
        reference: str,
    ) -> str | None:
        handle = self.handle_for_authoring_reference(reference)
        return handle.alias if handle is not None else None

    def display_for_authoring_reference(self, reference: str) -> str | None:
        handle = self.handle_for_authoring_reference(reference)
        return handle.display_value if handle is not None else None


__all__ = [
    "AUTHORING_RECORD_METADATA_KEY",
    "MODEL_EVIDENCE_MARKER_RE",
    "MODEL_EVIDENCE_REFERENCE_RE",
    "EvidenceRecord",
    "EvidenceRecordField",
    "EvidenceRecordIndex",
    "ModelEvidenceReferenceIndex",
    "model_evidence_cell",
    "model_references_in",
    "rebind_model_references",
]
