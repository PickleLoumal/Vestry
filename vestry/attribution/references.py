"""Deterministic run-local references for model-facing evidence selection."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vestry.attribution.anchors import VALUE_LINK_RE, value_anchor
from vestry.attribution.contracts import (
    AUTHORING_RECORD_METADATA_KEY,
    AttributionRunSnapshot,
    EvidenceHandle,
    EvidenceItem,
)

MODEL_EVIDENCE_REFERENCE_RE = re.compile(r"^v[1-9][0-9]*$")
MODEL_EVIDENCE_MARKER_RE = re.compile(
    r"\[(?P<kind>value|cite):(?P<refs>v[1-9][0-9]*(?:\s*,\s*v[1-9][0-9]*)*)\]"
)
_REFERENCE_FIELDS = frozenset(
    {"ref", "refs", "model_ref", "formula_ref", "evidence_ref"}
)


def model_references_in(value: Any, *, field: str = "") -> frozenset[str]:
    """Read declared projection refs and authored markers, including JSON outputs."""

    if isinstance(value, Mapping):
        return frozenset().union(
            *(model_references_in(item, field=key) for key, item in value.items())
        )
    if isinstance(value, (list, tuple)):
        return frozenset().union(
            *(model_references_in(item, field=field) for item in value)
        )
    if not isinstance(value, str):
        return frozenset()
    if field in _REFERENCE_FIELDS and MODEL_EVIDENCE_REFERENCE_RE.fullmatch(value):
        return frozenset({value})
    if value.lstrip().startswith(("{", "[")):
        try:
            decoded = json.loads(value)
        except ValueError:
            pass
        else:
            return model_references_in(decoded)
    return frozenset(
        reference.strip()
        for match in MODEL_EVIDENCE_MARKER_RE.finditer(value)
        for reference in match.group("refs").split(",")
    ) | frozenset(
        match.group("reference")
        for match in VALUE_LINK_RE.finditer(value)
        if MODEL_EVIDENCE_REFERENCE_RE.fullmatch(match.group("reference"))
    )


def rebind_model_references(
    value: Any, references: Mapping[str, str], *, field: str = ""
) -> Any:
    """Reproject run-local refs using an explicit canonical identity mapping.

    Unknown refs fail closed so a historical v1 can never silently select the
    current run's unrelated v1. Ordinary prose and numbers are unchanged.
    """

    if isinstance(value, Mapping):
        return {
            key: rebind_model_references(item, references, field=key)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [
            rebind_model_references(item, references, field=field) for item in value
        ]
    if not isinstance(value, str):
        return value
    if field in _REFERENCE_FIELDS and MODEL_EVIDENCE_REFERENCE_RE.fullmatch(value):
        return references[value]
    if value.lstrip().startswith(("{", "[")):
        try:
            decoded = json.loads(value)
        except ValueError:
            pass
        else:
            return json.dumps(
                rebind_model_references(decoded, references), ensure_ascii=False
            )
    value = VALUE_LINK_RE.sub(
        lambda match: (
            f"[{match.group('label')}](value:{references[match.group('reference')]})"
        ),
        value,
    )
    return MODEL_EVIDENCE_MARKER_RE.sub(
        lambda match: "["
        + match.group("kind")
        + ":"
        + ",".join(references[ref.strip()] for ref in match.group("refs").split(","))
        + "]",
        value,
    )


def model_evidence_cell(reference: str, item: Mapping[str, Any]) -> dict[str, str]:
    """One authoring interface for a canonical value or source observation.

    A citation selects evidence; a value annotation carries the visible label
    and the identity to validate. Tool views share this authoring contract.
    """

    if MODEL_EVIDENCE_REFERENCE_RE.fullmatch(reference) is None:
        raise ValueError("Evidence projection requires a current model reference")
    cell = {
        "ref": reference,
        "value": str(item.get("display_value") or ""),
        "citation_marker": f"[cite:{reference}]",
    }
    quantity = item.get("quantity")
    if isinstance(quantity, Mapping):
        cell.update(
            formula_ref=reference,
            value_marker=value_anchor(reference, cell["value"]),
        )
        # Selection and calculation must see the same producer-owned identity.
        # In particular a period total is not a monthly rate, and 20% resolves
        # to 20, not .2. Do not make the model infer either from display text.
        for source, target in (
            ("decimal_value", "formula_value"),
            ("dimension", "dimension"),
            ("canonical_unit", "unit"),
            ("per_unit", "per_unit"),
            ("measure", "measure"),
            ("temporal_scope", "temporal_scope"),
            ("entity_scope", "entity_scope"),
            ("semantic_role", "semantic_role"),
        ):
            value = quantity.get(source)
            if value is not None:
                cell[target] = str(value)
        metadata = item.get("metadata")
        if isinstance(metadata, Mapping) and metadata.get("ledger_id"):
            cell["ledger_id"] = str(metadata["ledger_id"])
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
    handle_by_alias: dict[str, EvidenceHandle]

    @classmethod
    def from_snapshot(
        cls,
        snapshot: AttributionRunSnapshot,
    ) -> ModelEvidenceReferenceIndex:
        evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
        evidence_by_reference: dict[str, EvidenceItem] = {}
        handle_by_reference: dict[str, EvidenceHandle] = {}
        reference_by_evidence_id: dict[str, str] = {}
        handle_by_alias: dict[str, EvidenceHandle] = {}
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
            handle_by_alias[handle.alias] = handle
        return cls(
            evidence_by_reference=evidence_by_reference,
            handle_by_reference=handle_by_reference,
            reference_by_evidence_id=reference_by_evidence_id,
            evidence_by_id=evidence_by_id,
            handle_by_alias=handle_by_alias,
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
        """Resolve one model-authored ref, including legacy opaque aliases.

        ``vN`` is the public authoring interface. Opaque aliases remain accepted
        only so in-flight durable runs and older providers can finish safely;
        they are never projected back to the model.
        """

        normalized = reference.strip()
        handle = self.handle_by_reference.get(normalized)
        if handle is not None:
            return handle
        return self.handle_by_alias.get(normalized)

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
