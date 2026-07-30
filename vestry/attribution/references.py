"""Deterministic run-local references for model-facing evidence selection."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vestry.attribution.contracts import (
    AUTHORING_RECORD_METADATA_KEY,
    AttributionRunSnapshot,
    EvidenceHandle,
    EvidenceItem,
)

MODEL_EVIDENCE_REFERENCE_RE = re.compile(r"^v[1-9][0-9]*$")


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
        field_id
        for item in value
        if (field_id := _nonempty_string(item)) is not None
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
                or (
                    evidence.quantity is None
                    and evidence.literal is None
                )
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
            fields = tuple(
                fields_by_id[field_id] for field_id in required_field_ids
            )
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
    "MODEL_EVIDENCE_REFERENCE_RE",
    "EvidenceRecord",
    "EvidenceRecordField",
    "EvidenceRecordIndex",
    "ModelEvidenceReferenceIndex",
]
